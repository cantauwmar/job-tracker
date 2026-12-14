import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from harness.check_links import check_single_url, cleanup_dead_drafts, extract_apply_url


def _make_response(status_code=200, text="", url="https://example.com/job/1"):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.url = url
    return resp


def _create_test_db(db_path: str, rows: list[dict]):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE applications (
            id INTEGER PRIMARY KEY,
            company TEXT NOT NULL,
            position TEXT NOT NULL,
            job_type TEXT NOT NULL DEFAULT 'IT_STUDENT',
            status TEXT NOT NULL DEFAULT 'DRAFT',
            hourly_wage REAL,
            hours_per_week TEXT,
            location TEXT,
            distance TEXT,
            contact TEXT,
            job_url TEXT,
            applied_date TEXT,
            notes TEXT
        )
        """
    )
    for row in rows:
        cur.execute(
            "INSERT INTO applications (id, company, position, status, job_url) VALUES (?, ?, ?, ?, ?)",
            (row["id"], row["company"], row["position"], row["status"], row["job_url"]),
        )
    conn.commit()
    conn.close()


def _fetch_all_rows(db_path: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    rows = cur.execute("SELECT id, status, job_url FROM applications ORDER BY id").fetchall()
    conn.close()
    return rows


class TestExtractApplyUrl(unittest.TestCase):
    def test_extracts_primary_cta_over_nav_footer_and_social_links(self):
        html = """
        <html>
          <body>
            <nav>
              <a href="/privacy">Datenschutz</a>
              <a href="/jobs/search">Search</a>
              <a href="#top">Top</a>
              <a href="javascript:void(0)">Menu</a>
            </nav>
            <main>
              <h1>Werkstudent Softwareentwicklung</h1>
              <a href="https://twitter.com/intent/tweet?text=Apply+now">Share</a>
              <a href="https://boards.greenhouse.io/acme/jobs/98765" class="apply-btn">Jetzt bewerben</a>
            </main>
            <footer>
              <a href="mailto:privacy@board.example">Privacy Contact</a>
              <a href="/impressum">Impressum</a>
            </footer>
          </body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        extracted = extract_apply_url(soup, "https://board.example/jobs/123")
        self.assertEqual(extracted, "https://boards.greenhouse.io/acme/jobs/98765")

    def test_resolves_relative_apply_url_with_urljoin(self):
        html = """
        <html>
          <body>
            <a href="#apply-section">Jump to apply</a>
            <a href="../apply/form-42" aria-label="Apply now">Apply</a>
          </body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        extracted = extract_apply_url(soup, "https://careers.example.com/de/jobs/42")
        self.assertEqual(extracted, "https://careers.example.com/de/apply/form-42")

    def test_extracts_from_form_action(self):
        html = """
        <html>
          <body>
            <form action="/jobs/search" method="get">
              <input name="q" />
              <button type="submit">Search</button>
            </form>
            <form action="/external/bewerben/555" method="post" class="application-form">
              <button type="submit">Online bewerben</button>
            </form>
          </body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        extracted = extract_apply_url(soup, "https://portal.example.de/stelle/555")
        self.assertEqual(extracted, "https://portal.example.de/external/bewerben/555")

    def test_extracts_from_json_ld_when_no_anchor_cta(self):
        html = """
        <html>
          <head>
            <script type="application/ld+json">
              {
                "@context": "https://schema.org",
                "@type": "JobPosting",
                "title": "Backend Intern",
                "url": "https://board.example/job/77",
                "sameAs": "https://jobs.lever.co/acme/abc-77"
              }
            </script>
          </head>
          <body>
            <p>Great engineering role.</p>
          </body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        extracted = extract_apply_url(soup, "https://board.example/job/77")
        self.assertEqual(extracted, "https://jobs.lever.co/acme/abc-77")

    def test_does_not_reject_ats_url_with_search_in_company_slug(self):
        html = '<a href="https://boards.greenhouse.io/searchmetrics/jobs/42">Apply</a>'
        soup = BeautifulSoup(html, "html.parser")
        extracted = extract_apply_url(soup, "https://aggregator.example/job/42")
        self.assertEqual(extracted, "https://boards.greenhouse.io/searchmetrics/jobs/42")

    def test_ignores_tel_javascript_hash_and_self_urls(self):
        html = """
        <html><body>
          <a href="tel:+49123456789" class="apply-btn">Jetzt bewerben</a>
          <a href="javascript:void(0)" class="apply-btn">Apply Now</a>
          <a href="https://board.example/jobs/42#apply" class="apply-btn">Apply Now</a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")
        self.assertIsNone(extract_apply_url(soup, "https://board.example/jobs/42"))

    def test_extracts_json_ld_apply_url_and_nested_url_while_ignoring_boolean_direct_apply(self):
        html = """
        <html>
          <head>
            <script type="application/ld+json">
              {
                "@context": "https://schema.org",
                "@type": "JobPosting",
                "title": "Werkstudent Backend",
                "directApply": true,
                "url": "https://board.example/jobs/88",
                "applyUrl": "https://ats.example.com/apply/88"
              }
            </script>
          </head>
          <body><p>Role details</p></body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(
            extract_apply_url(soup, "https://board.example/jobs/88"),
            "https://ats.example.com/apply/88",
        )

        html_nested = """
        <html>
          <head>
            <script type="application/ld+json">
              {
                "@type": "JobPosting",
                "directApply": "true",
                "applyUrl": {"url": "/external/apply/89"}
              }
            </script>
          </head>
          <body><p>Role details</p></body>
        </html>
        """
        soup_nested = BeautifulSoup(html_nested, "html.parser")
        self.assertEqual(
            extract_apply_url(soup_nested, "https://board.example/jobs/89"),
            "https://board.example/external/apply/89",
        )

    def test_extracts_data_href_when_href_is_javascript_void(self):
        html = """
        <html><body>
          <a href="javascript:void(0)" data-href="https://boards.greenhouse.io/acme/jobs/1" class="apply-btn">
            Jetzt bewerben
          </a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(
            extract_apply_url(soup, "https://board.example/jobs/90"),
            "https://boards.greenhouse.io/acme/jobs/1",
        )


class TestCheckSingleUrlTwoHop(unittest.TestCase):
    @patch("harness.check_links.requests.get")
    def test_empty_job_url_kept_alive_without_http(self, mock_get):
        row = {"id": 99, "company": "NoUrlCo", "position": "Dev", "job_url": "", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertFalse(is_dead)
        self.assertEqual(reason, "Keine URL")
        self.assertEqual(mock_get.call_count, 0)

    @patch("harness.check_links.requests.get")
    def test_hop1_404_410_dead_and_403_timeout_auth_wall_alive(self, mock_get):
        mock_get.return_value = _make_response(404, "Not found", "https://board.example/1")
        _, _, _, is_dead, _ = check_single_url(
            {"id": 100, "company": "C", "position": "P", "job_url": "https://board.example/1", "status": "DRAFT"}
        )
        self.assertTrue(is_dead)

        mock_get.return_value = _make_response(403, "Forbidden", "https://board.example/2")
        _, _, _, is_dead, reason = check_single_url(
            {"id": 101, "company": "C", "position": "P", "job_url": "https://board.example/2", "status": "DRAFT"}
        )
        self.assertFalse(is_dead)
        self.assertIn("403", reason)

        mock_get.return_value = _make_response(200, "<html><body>Please sign in to apply</body></html>", "https://www.stepstone.de/login")
        _, _, _, is_dead, reason = check_single_url(
            {"id": 102, "company": "C", "position": "P", "job_url": "https://www.stepstone.de/stellenangebote--1", "status": "DRAFT"}
        )
        self.assertFalse(is_dead)
        self.assertIn("Auth-Wall", reason)

        mock_get.side_effect = requests.exceptions.Timeout("timeout")
        _, _, _, is_dead, reason = check_single_url(
            {"id": 103, "company": "C", "position": "P", "job_url": "https://board.example/3", "status": "DRAFT"}
        )
        self.assertFalse(is_dead)
        self.assertIn("Timeout/Fehler", reason)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_404_marks_dead(self, mock_get):
        board_html = '<a href="https://boards.greenhouse.io/acme/jobs/404">Jetzt bewerben</a>'
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/1"),
            _make_response(404, "Not Found", "https://boards.greenhouse.io/acme/jobs/404"),
        ]
        row = {"id": 1, "company": "Acme", "position": "Dev", "job_url": "https://board.example/job/1", "status": "DRAFT"}
        app_id, _, _, is_dead, reason = check_single_url(row)
        self.assertEqual(app_id, 1)
        self.assertTrue(is_dead)
        self.assertIn("Hop-2 HTTP 404", reason)
        self.assertEqual(mock_get.call_count, 2)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_410_marks_dead(self, mock_get):
        board_html = '<a href="https://jobs.lever.co/acme/old-id/apply">Apply now</a>'
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/2"),
            _make_response(410, "Gone", "https://jobs.lever.co/acme/old-id/apply"),
        ]
        row = {"id": 2, "company": "Acme", "position": "QA", "job_url": "https://board.example/job/2", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertIn("Hop-2 HTTP 410", reason)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_expired_ats_message_marks_dead(self, mock_get):
        board_html = '<a href="https://acme.jobs.personio.de/job/99">Zur Bewerbung</a>'
        ats_html = """
        <html><body>
          <script>var config = {"env": "prod"};</script>
          <div class="banner">This position has been filled and is no longer accepting applications.</div>
        </body></html>
        """
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/3"),
            _make_response(200, ats_html, "https://acme.jobs.personio.de/job/99"),
        ]
        row = {"id": 3, "company": "Acme", "position": "Intern", "job_url": "https://board.example/job/3", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertIn("Hop-2 Abgelaufen", reason)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_german_closed_message_after_long_scripts_marks_dead(self, mock_get):
        board_html = '<a href="https://join.com/companies/acme/123-dev/apply">Online bewerben</a>'
        huge_script = "<script>" + ("x = 1; " * 2000) + "</script>"
        ats_html = f"<html><body>{huge_script}<main><p>Die Stelle wurde bereits besetzt.</p></main></body></html>"
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/4"),
            _make_response(200, ats_html, "https://join.com/companies/acme/123-dev/apply"),
        ]
        row = {"id": 4, "company": "Acme", "position": "Dev", "job_url": "https://board.example/job/4", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertIn("Hop-2 Abgelaufen", reason)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_auth_wall_url_kept_alive_without_second_fetch(self, mock_get):
        board_html = '<a href="https://www.xing.com/login?redirect=/jobs/123">Jetzt bewerben</a>'
        mock_get.return_value = _make_response(200, board_html, "https://www.xing.com/jobs/123")
        row = {"id": 5, "company": "XingCo", "position": "SWE", "job_url": "https://www.xing.com/jobs/123", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertFalse(is_dead)
        self.assertIn("Auth-Wall", reason)
        self.assertEqual(mock_get.call_count, 1)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_redirects_to_login_wall_kept_alive(self, mock_get):
        board_html = '<a href="https://www.stepstone.de/apply/12345">Jetzt bewerben</a>'
        mock_get.side_effect = [
            _make_response(200, board_html, "https://www.stepstone.de/stellenangebote--Dev-12345.html"),
            _make_response(200, "<form>Anmelden</form>", "https://www.stepstone.de/candidate/login?next=12345"),
        ]
        row = {"id": 6, "company": "StepCo", "position": "SWE", "job_url": "https://www.stepstone.de/stellenangebote--Dev-12345.html", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertFalse(is_dead)
        self.assertIn("Auth-Wall", reason)
        self.assertEqual(mock_get.call_count, 2)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_bot_protection_403_429_503_kept_alive(self, mock_get):
        board_html = '<a href="https://acme.wd3.myworkdayjobs.com/en/job/1/apply">Apply on company site</a>'
        for code in (401, 403, 429, 503):
            with self.subTest(status_code=code):
                mock_get.reset_mock()
                mock_get.side_effect = [
                    _make_response(200, board_html, "https://board.example/job/7"),
                    _make_response(code, "Protected", "https://acme.wd3.myworkdayjobs.com/en/job/1/apply"),
                ]
                row = {"id": 7, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/7", "status": "DRAFT"}
                _, _, _, is_dead, reason = check_single_url(row)
                self.assertFalse(is_dead)
                self.assertIn(str(code), reason)

    @patch("harness.check_links.requests.get")
    def test_mailto_apply_link_and_direct_mailto_kept_alive_without_extra_fetch(self, mock_get):
        # Case 1: direct mailto job_url -> 0 HTTP calls
        row_direct = {"id": 8, "company": "MailCo", "position": "Dev", "job_url": "mailto:jobs@mailco.example", "status": "DRAFT"}
        _, _, _, is_dead_direct, reason_direct = check_single_url(row_direct)
        self.assertFalse(is_dead_direct)
        self.assertEqual(reason_direct, "Aktiv (mailto)")
        self.assertEqual(mock_get.call_count, 0)

        # Case 2: 200 job board with mailto apply link -> only 1 HTTP call (Hop 1)
        board_html = '<a href="mailto:recruiting@mailco.example" class="apply-btn">Jetzt bewerben</a>'
        mock_get.return_value = _make_response(200, board_html, "https://board.example/job/9")
        row_hop2 = {"id": 9, "company": "MailCo", "position": "Dev", "job_url": "https://board.example/job/9", "status": "DRAFT"}
        _, _, _, is_dead_hop2, reason_hop2 = check_single_url(row_hop2)
        self.assertFalse(is_dead_hop2)
        self.assertEqual(reason_hop2, "Aktiv (mailto)")
        self.assertEqual(mock_get.call_count, 1)

    @patch("harness.check_links.requests.get")
    def test_hop1_200_hop2_active_ats_kept_alive(self, mock_get):
        board_html = """
        <html>
          <head><a href="/login">Anmelden</a></head>
          <body><a href="https://jobs.ashbyhq.com/acme/role-123/application">Apply Now</a></body>
        </html>
        """
        ats_html = """
        <html><body>
          <h1>Apply for Working Student Software Engineer</h1>
          <form><input name="first_name" /><button type="submit">Submit application</button></form>
        </body></html>
        """
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/10"),
            _make_response(200, ats_html, "https://jobs.ashbyhq.com/acme/role-123/application"),
        ]
        row = {"id": 10, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/10", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertFalse(is_dead)
        self.assertEqual(reason, "Aktiv")
        self.assertEqual(mock_get.call_count, 2)

    @patch("harness.check_links.requests.get")
    def test_hop2_timeout_or_connection_error_kept_alive(self, mock_get):
        board_html = '<a href="https://ats.example.com/apply/11">Jetzt bewerben</a>'
        for exc in (requests.exceptions.Timeout("timed out"), requests.exceptions.ConnectionError("refused")):
            with self.subTest(exc=type(exc).__name__):
                mock_get.reset_mock()
                mock_get.side_effect = [
                    _make_response(200, board_html, "https://board.example/job/11"),
                    exc,
                ]
                row = {"id": 11, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/11", "status": "DRAFT"}
                _, _, _, is_dead, reason = check_single_url(row)
                self.assertFalse(is_dead)
                self.assertIn("Hop-2 Timeout/Fehler", reason)

    @patch("harness.check_links.requests.get")
    def test_json_ld_and_relative_url_checked_in_hop2(self, mock_get):
        board_html = """
        <html>
          <head>
            <script type="application/ld+json">
              {"@type": "JobPosting", "sameAs": "/ats/closed-role"}
            </script>
          </head>
          <body><p>Role description</p></body>
        </html>
        """
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/jobs/12"),
            _make_response(404, "Gone", "https://board.example/ats/closed-role"),
        ]
        row = {"id": 12, "company": "Acme", "position": "SWE", "job_url": "https://board.example/jobs/12", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertEqual(mock_get.call_args_list[1].args[0], "https://board.example/ats/closed-role")
        self.assertIn("Hop-2 HTTP 404", reason)

    @patch("harness.check_links.requests.get")
    def test_hop1_stepstone_search_redirect_marks_dead(self, mock_get):
        mock_get.return_value = _make_response(
            200,
            "<html><body>Suchergebnisse</body></html>",
            "https://www.stepstone.de/jobs/werkstudent-it/in-berlin",
        )
        row = {
            "id": 13,
            "company": "StepCo",
            "position": "Werkstudent",
            "job_url": "https://www.stepstone.de/stellenangebote--Werkstudent-999.html",
            "status": "DRAFT",
        }
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertIn("Redirect", reason)

    @patch("harness.check_links.requests.get")
    def test_not_accepting_via_email_or_agencies_stays_alive_while_closed_phrasing_marks_dead(self, mock_get):
        for disclaimer in (
            "We are not accepting applications via email. Please apply using the button below.",
            "We are not accepting applications from recruitment agencies.",
        ):
            with self.subTest(disclaimer=disclaimer):
                mock_get.reset_mock()
                board_html = f'<p>{disclaimer}</p><a href="https://boards.greenhouse.io/acme/jobs/1">Apply now</a>'
                mock_get.side_effect = [
                    _make_response(200, board_html, "https://board.example/job/14"),
                    _make_response(200, "<form><input name='email' /></form>", "https://boards.greenhouse.io/acme/jobs/1"),
                ]
                row = {"id": 14, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/14", "status": "DRAFT"}
                _, _, _, is_dead, reason = check_single_url(row)
                self.assertFalse(is_dead)
                self.assertEqual(reason, "Aktiv")
                self.assertEqual(mock_get.call_count, 2)

        for closed_msg in (
            "We are not accepting applications at this time.",
            "This posting is not accepting further applications.",
            "We are not accepting new applications for this role.",
        ):
            with self.subTest(closed_msg=closed_msg):
                mock_get.reset_mock()
                mock_get.side_effect = None
                mock_get.return_value = _make_response(200, f"<p>{closed_msg}</p>", "https://board.example/job/15")
                row = {"id": 15, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/15", "status": "DRAFT"}
                _, _, _, is_dead, reason = check_single_url(row)
                self.assertTrue(is_dead)
                self.assertIn("Abgelaufen", reason)

    @patch("harness.check_links.requests.get")
    def test_hop2_follows_javascript_void_data_href_and_detects_404(self, mock_get):
        board_html = '<a href="javascript:void(0)" data-href="https://boards.greenhouse.io/acme/jobs/404">Jetzt bewerben</a>'
        mock_get.side_effect = [
            _make_response(200, board_html, "https://board.example/job/16"),
            _make_response(404, "Not Found", "https://boards.greenhouse.io/acme/jobs/404"),
        ]
        row = {"id": 16, "company": "Acme", "position": "SWE", "job_url": "https://board.example/job/16", "status": "DRAFT"}
        _, _, _, is_dead, reason = check_single_url(row)
        self.assertTrue(is_dead)
        self.assertIn("Hop-2 HTTP 404", reason)
        self.assertEqual(mock_get.call_count, 2)


class TestCleanupDeadDraftsDbIntegration(unittest.TestCase):
    @patch("harness.check_links.requests.get")
    def test_deletes_only_dead_draft_and_entwurf_never_non_draft(self, mock_get):
        board_dead_hop2 = '<a href="https://ats.example/dead-form">Jetzt bewerben</a>'
        board_alive_hop2 = '<a href="https://ats.example/live-form">Jetzt bewerben</a>'

        def fake_get(url, **kwargs):
            if url == "https://board.example/dead-draft":
                return _make_response(200, board_dead_hop2, url)
            if url == "https://board.example/dead-entwurf":
                return _make_response(200, board_dead_hop2, url)
            if url == "https://ats.example/dead-form":
                return _make_response(404, "Not found", url)
            if url == "https://board.example/live-draft":
                return _make_response(200, board_alive_hop2, url)
            if url == "https://ats.example/live-form":
                return _make_response(200, "<form><input name='email' /></form>", url)
            return _make_response(404, "Should not even be fetched for non-draft", url)

        mock_get.side_effect = fake_get

        rows = [
            {"id": 1, "company": "DeadDraftCo", "position": "Dev", "status": "DRAFT", "job_url": "https://board.example/dead-draft"},
            {"id": 2, "company": "DeadEntwurfCo", "position": "Dev", "status": "Entwurf", "job_url": "https://board.example/dead-entwurf"},
            {"id": 3, "company": "LiveDraftCo", "position": "Dev", "status": "DRAFT", "job_url": "https://board.example/live-draft"},
            {"id": 4, "company": "AppliedCo", "position": "Dev", "status": "APPLIED", "job_url": "https://board.example/applied-404"},
            {"id": 5, "company": "BeworbenCo", "position": "Dev", "status": "Beworben", "job_url": "https://board.example/beworben-404"},
            {"id": 6, "company": "FirstRoundCo", "position": "Dev", "status": "FIRST_ROUND", "job_url": "https://board.example/first-404"},
            {"id": 7, "company": "TechCo", "position": "Dev", "status": "TECH_INTERVIEW", "job_url": "https://board.example/tech-404"},
            {"id": 8, "company": "OfferCo", "position": "Dev", "status": "OFFER", "job_url": "https://board.example/offer-404"},
            {"id": 9, "company": "RejectedCo", "position": "Dev", "status": "REJECTED", "job_url": "https://board.example/rejected-404"},
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_applications.db")
            _create_test_db(db_path, rows)

            # Dry run must report dead drafts without deleting anything
            dry_result = cleanup_dead_drafts(dry_run=True, db_path=db_path)
            self.assertEqual(dry_result["status"], "ok")
            self.assertEqual(dry_result["checked"], 3)
            self.assertEqual(dry_result["removed_count"], 2)
            self.assertTrue(dry_result["dry_run"])
            self.assertEqual({item["id"] for item in dry_result["removed"]}, {1, 2})
            self.assertEqual(len(_fetch_all_rows(db_path)), 9)

            # Real run must delete ONLY ids 1 and 2, keeping id 3 (alive draft) and 4..9 (non-drafts)
            real_result = cleanup_dead_drafts(dry_run=False, db_path=db_path)
            self.assertEqual(real_result["status"], "ok")
            self.assertEqual(real_result["checked"], 3)
            self.assertEqual(real_result["removed_count"], 2)
            self.assertFalse(real_result["dry_run"])
            self.assertEqual({item["id"] for item in real_result["removed"]}, {1, 2})

            remaining = _fetch_all_rows(db_path)
            remaining_ids = [r[0] for r in remaining]
            self.assertEqual(remaining_ids, [3, 4, 5, 6, 7, 8, 9])


class TestCheckLinksEndpoint(unittest.TestCase):
    def test_manual_check_links_endpoint_calls_cleanup_and_handles_errors(self):
        from fastapi.testclient import TestClient
        import main

        client = TestClient(main.app)
        sample_res = {
            "status": "ok",
            "checked": 4,
            "removed_count": 1,
            "removed": [{"id": 10, "company": "DeadCo", "position": "Dev", "reason": "HTTP 404"}],
            "dry_run": False,
        }
        with patch.object(main, "cleanup_dead_drafts", return_value=sample_res) as mock_clean:
            resp = client.post("/api/applications/check-links")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), sample_res)
            mock_clean.assert_called_once_with(dry_run=False)

        with patch.object(main, "cleanup_dead_drafts", side_effect=RuntimeError("DB locked")):
            resp_err = client.post("/api/applications/check-links")
            self.assertEqual(resp_err.status_code, 500)
            self.assertIn("Link-Check fehlgeschlagen", resp_err.json()["detail"])

    def test_auto_dead_link_check_triggered_once_when_scout_finishes(self):
        from fastapi.testclient import TestClient
        import main

        client = TestClient(main.app)
        fake_proc = MagicMock()
        fake_proc.pid = 424242
        fake_proc.poll.return_value = 0

        with patch.object(main, "SCOUT_PROCESS", fake_proc), \
             patch.object(main, "_LAST_CHECKED_SCOUT_PID", None), \
             patch.object(main, "_trigger_auto_dead_link_check", return_value=True) as mock_trig:
            r1 = client.get("/api/scout/status")
            r2 = client.get("/api/scout/status")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            mock_trig.assert_called_once()


if __name__ == "__main__":
    unittest.main()
