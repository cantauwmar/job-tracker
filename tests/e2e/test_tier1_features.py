import inspect
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

import harness.apply_copilot as copilot_mod
import harness.check_links as check_links_mod
import main as main_mod
from tests.e2e.helpers import (
    ALL_R3_PROFILE_KEYS,
    APPLY_KIT_TOP_LEVEL_KEYS,
    CORE_PROFILE_KEYS,
    MINIMAL_PDF_B64,
    MINIMAL_PDF_BYTES,
    PROJECT_ROOT,
    IsolatedBackendEnv,
    IsolatedLinksEnv,
    PlaywrightChromeRunner,
    build_kit_from_profile,
    git_tracked_files,
    load_synthetic_profile,
    make_mock_response,
    scan_text_for_privacy_violations,
)


class TestF1ExtendedProfilePayload(unittest.TestCase):
    """F1: Extended Profile Payload Exposure (14 R3 fields + email fallback)."""

    def test_active_kit_exposes_all_14_r3_profile_fields(self):
        with IsolatedBackendEnv() as env:
            env.seed_application()
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            profile = resp.json()["profile"]
            for key in ALL_R3_PROFILE_KEYS:
                self.assertIn(key, profile, f"Missing R3 key '{key}' in /api/apply-kit/active profile")
                self.assertEqual(profile[key], env.profile[key])

    def test_active_kit_exposes_core_and_email_fallback_fields(self):
        with IsolatedBackendEnv() as env:
            env.seed_application()
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            profile = resp.json()["profile"]
            for key in CORE_PROFILE_KEYS:
                self.assertIn(key, profile, f"Missing core key '{key}' in /api/apply-kit/active profile")
            self.assertEqual(profile["email"], env.profile["email"])
            self.assertEqual(profile["apply_email"], env.profile["apply_email"])

    def test_apply_email_falls_back_to_email_when_missing(self):
        with IsolatedBackendEnv(profile_overrides={"apply_email": "", "email": "fallback@example.org"}) as env:
            env.seed_application()
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            profile = resp.json()["profile"]
            self.assertEqual(profile["apply_email"], "fallback@example.org")
            self.assertEqual(profile["email"], "fallback@example.org")

    def test_per_id_kit_exposes_all_14_r3_profile_fields(self):
        with IsolatedBackendEnv() as env:
            app1 = env.seed_application(company="Alpha GmbH")
            env.seed_application(company="Beta AG")
            resp = env.client.get(f"/api/apply-kit/{app1['id']}")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["app_id"], app1["id"])
            for key in ALL_R3_PROFILE_KEYS:
                self.assertEqual(data["profile"].get(key), env.profile[key])

    def test_kit_wage_derivation_from_hourly_wage_and_notes(self):
        with IsolatedBackendEnv() as env:
            app_fixed = env.seed_application(company="Fixed", hourly_wage=21.5)
            app_range = env.seed_application(company="Range", hourly_wage=None, notes="Gehalt: 17 - 20 € pro Stunde")
            app_default = env.seed_application(company="Default", hourly_wage=None, notes="Keine Angabe")

            r1 = env.client.get(f"/api/apply-kit/{app_fixed['id']}").json()
            self.assertEqual(r1["expected_wage_num"], "21.50")
            self.assertEqual(r1["expected_wage_text"], "21.50 €/h")

            r2 = env.client.get(f"/api/apply-kit/{app_range['id']}").json()
            self.assertEqual(r2["expected_wage_num"], "19.50")

            r3 = env.client.get(f"/api/apply-kit/{app_default['id']}").json()
            self.assertEqual(r3["expected_wage_num"], "18")
            self.assertEqual(r3["expected_wage_text"], "18 €/h")

    def test_kit_top_level_contract_keys_and_urls(self):
        with IsolatedBackendEnv() as env:
            app = env.seed_application(company="Gamma GmbH")
            env.create_tailored_artifacts(app["id"], "Gamma", cover_text="Individuelles Anschreiben")
            env.create_transcript_pdf()
            resp = env.client.get(f"/api/apply-kit/{app['id']}")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            for key in APPLY_KIT_TOP_LEVEL_KEYS:
                self.assertIn(key, data, f"Missing top-level apply-kit key '{key}'")
            self.assertTrue(data["has_tailored_pdfs"])
            self.assertEqual(data["cover_letter_text"], "Individuelles Anschreiben")
            self.assertEqual(data["transcript_url"], "/api/apply-kit/transcript")
            self.assertTrue(data["cv_url"].startswith("/output/"))
            self.assertTrue(data["cover_letter_url"].startswith("/output/"))


class TestF2PerIdApplyKitAndSelection(unittest.TestCase):
    """F2: Per-ID Apply-Kit, Selection Endpoints, Newest-First Sort & Stale Fallback."""

    def test_get_applications_ordered_newest_first(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="First Corp")
            a2 = env.seed_application(company="Second Corp")
            a3 = env.seed_application(company="Third Corp")
            resp = env.client.get("/api/applications")
            self.assertEqual(resp.status_code, 200)
            items = resp.json()
            self.assertEqual([item["id"] for item in items], [a3["id"], a2["id"], a1["id"]])
            for item in items:
                for field in ("id", "company", "position", "status", "job_url", "hourly_wage", "notes"):
                    self.assertIn(field, item)

    def test_get_apply_kit_by_id_without_prepare_apply(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="EmailOnly GmbH", position="Working Student")
            env.seed_application(company="Newer GmbH")
            resp = env.client.get(f"/api/apply-kit/{a1['id']}")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["app_id"], a1["id"])
            self.assertEqual(data["company"], "EmailOnly GmbH")
            self.assertEqual(data["position"], "Working Student")

    def test_post_select_apply_kit_persists_active_id_and_returns_payload(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="Target GmbH")
            env.seed_application(company="Other GmbH")
            sel = env.client.post(f"/api/apply-kit/select/{a1['id']}")
            self.assertEqual(sel.status_code, 200)
            self.assertEqual(sel.json()["app_id"], a1["id"])
            self.assertTrue(env.active_apply_file.exists())

            active = env.client.get("/api/apply-kit/active")
            self.assertEqual(active.status_code, 200)
            self.assertEqual(active.json()["app_id"], a1["id"])

    def test_get_active_kit_defaults_to_latest_when_no_active_file(self):
        with IsolatedBackendEnv() as env:
            env.seed_application(company="Older AG")
            a2 = env.seed_application(company="Newest AG")
            self.assertFalse(env.active_apply_file.exists())
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["app_id"], a2["id"])

    def test_select_switching_between_multiple_applications(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="Company One")
            a2 = env.seed_application(company="Company Two")

            self.assertEqual(env.client.post(f"/api/apply-kit/select/{a1['id']}").status_code, 200)
            self.assertEqual(env.client.get("/api/apply-kit/active").json()["app_id"], a1["id"])

            self.assertEqual(env.client.post(f"/api/apply-kit/select/{a2['id']}").status_code, 200)
            self.assertEqual(env.client.get("/api/apply-kit/active").json()["app_id"], a2["id"])

    def test_mark_applied_updates_status_for_selected_application(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="MarkTest GmbH", status="Entwurf")
            resp = env.client.post(f"/api/applications/{a1['id']}/mark-applied")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["new_status"], "Beworben")

            fetched = env.client.get(f"/api/applications/{a1['id']}").json()
            self.assertEqual(fetched["status"], "Beworben")


class TestF3PrivacyAndPiiRemediation(unittest.TestCase):
    """F3: Privacy & PII Remediation (dynamic master PDF globbing & zero PII in tracked files)."""

    def test_master_pdf_endpoint_resolves_cv_via_dynamic_glob(self):
        with IsolatedBackendEnv(create_master_pdfs=False) as env:
            (env.master_dir / "cv_generic_candidate_master.pdf").write_bytes(MINIMAL_PDF_BYTES)
            resp = env.client.get("/api/apply-kit/master/cv")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("content-type"), "application/pdf")
            self.assertTrue(resp.content.startswith(b"%PDF-"))

    def test_master_pdf_endpoint_resolves_cover_via_dynamic_glob(self):
        with IsolatedBackendEnv(create_master_pdfs=False) as env:
            (env.master_dir / "anschreiben_generic_candidate_master.pdf").write_bytes(MINIMAL_PDF_BYTES)
            resp = env.client.get("/api/apply-kit/master/cover")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("content-type"), "application/pdf")
            self.assertTrue(resp.content.startswith(b"%PDF-"))

    def test_tracked_files_contain_no_home_paths_or_secrets(self):
        violations = []
        for path in git_tracked_files():
            if not path.exists() or path.is_dir():
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            violations.extend(scan_text_for_privacy_violations(text, rel))
        self.assertEqual(violations, [], f"Privacy/secret violations found: {violations}")

    def test_tracked_main_and_scout_contain_no_hardcoded_personal_names(self):
        main_src = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"(?:cv|anschreiben)_[a-z]+_[a-z]+_master\.pdf", main_src, re.IGNORECASE),
            "main.py must not hardcode personal names in master PDF filenames",
        )
        scout_src = (PROJECT_ROOT / "harness" / "scout.py").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"Ich bin [A-ZÄÖÜ][a-zäöüß]+", scout_src),
            "harness/scout.py must not hardcode personal first-person name in prompt",
        )
        self.assertNotIn(
            "Technische Universität Berlin",
            scout_src,
            "harness/scout.py must load university/bio from profile rather than hardcoding it",
        )

    def test_profile_loader_falls_back_to_example_when_profile_missing(self):
        real_exists = os.path.exists

        def _fake_exists(p):
            if str(p).endswith(os.path.join("harness", "profile.json")):
                return False
            return real_exists(p)

        with patch("harness.apply_copilot.os.path.exists", side_effect=_fake_exists):
            loaded = copilot_mod.load_profile()
        self.assertEqual(loaded["name"], "Max Mustermann")
        for key in ALL_R3_PROFILE_KEYS:
            self.assertIn(key, loaded)

    def test_env_example_and_gitignore_protect_sensitive_artifacts(self):
        gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
        for required_pattern in (".env", "*.db", "harness/profile.json", "harness/.active_apply.json", "output/", "*.pdf"):
            self.assertIn(required_pattern, gitignore)
        env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(scan_text_for_privacy_violations(env_example, ".env.example"), [])


class TestF4TwoHopDeadLinkDetection(unittest.TestCase):
    """F4: 2-Hop Dead-Link Detection (outbound apply URL extraction + Hop-2 probes)."""

    def test_hop1_200_with_hop2_404_marks_draft_dead(self):
        hop1_html = '<html><body><h1>Python Dev</h1><a href="https://ats.example.com/apply/1">Jetzt bewerben</a></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 404, "Not Found")

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            app_id, _, _, is_dead, reason = check_links_mod.check_single_url({
                "id": 1, "company": "Acme", "position": "Dev",
                "job_url": "https://board.example.com/job/1", "status": "DRAFT",
            })
        self.assertEqual(app_id, 1)
        self.assertTrue(is_dead, f"Expected Hop-2 404 to be marked dead, got reason={reason}")

    def test_hop1_200_with_hop2_410_marks_draft_dead(self):
        hop1_html = '<html><body><a class="apply-cta" href="https://jobs.lever.co/acme/99/apply">Apply Now</a></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 410, "Gone")

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, reason = check_links_mod.check_single_url({
                "id": 2, "company": "Acme", "position": "Dev",
                "job_url": "https://board.example.com/job/2", "status": "DRAFT",
            })
        self.assertTrue(is_dead, f"Expected Hop-2 410 to be marked dead, got reason={reason}")

    def test_hop1_200_with_hop2_expired_phrase_marks_dead(self):
        hop1_html = '<html><body><a href="https://boards.greenhouse.io/acme/jobs/55">Apply on company site</a></body></html>'
        hop2_html = "<html><body><h1>Closed</h1><p>This position is no longer available.</p></body></html>"

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 200, hop2_html)

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, reason = check_links_mod.check_single_url({
                "id": 3, "company": "Acme", "position": "Dev",
                "job_url": "https://board.example.com/job/3", "status": "DRAFT",
            })
        self.assertTrue(is_dead, f"Expected Hop-2 expired phrase to be marked dead, got reason={reason}")

    def test_hop1_200_with_hop2_200_active_form_kept_alive(self):
        hop1_html = '<html><body><a href="https://join.com/companies/acme/jobs/12">Jetzt bewerben</a></body></html>'
        hop2_html = '<html><body><h1>Werkstudent</h1><form><input name="email"><button>Bewerbung absenden</button></form></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 200, hop2_html)

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 4, "company": "Acme", "position": "Dev",
                "job_url": "https://board.example.com/job/4", "status": "DRAFT",
            })
        self.assertFalse(is_dead)

    def test_hop1_extracts_apply_link_from_form_action_or_jsonld(self):
        hop1_form = '<html><body><form action="https://acme.jobs.personio.de/job/42"><button>Bewerben</button></form></body></html>'
        hop1_jsonld = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"JobPosting","title":"Dev","applyUrl":"https://ats.example.com/apply/43"}'
            '</script></head><body>Job description</body></html>'
        )

        for idx, html in enumerate((hop1_form, hop1_jsonld), start=10):
            def _mock_get(url, _h=html, **kwargs):
                if "board.example.com" in url:
                    return make_mock_response(url, 200, _h)
                return make_mock_response(url, 404, "Not Found")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                _, _, _, is_dead, reason = check_links_mod.check_single_url({
                    "id": idx, "company": "Acme", "position": "Dev",
                    "job_url": f"https://board.example.com/job/{idx}", "status": "DRAFT",
                })
            self.assertTrue(is_dead, f"Expected Hop-2 extraction dead for case {idx}, got reason={reason}")

    def test_cleanup_dead_drafts_deletes_confirmed_2hop_dead_from_db(self):
        with IsolatedLinksEnv() as lenv:
            alive_id = lenv.insert_row("AliveCo", "Dev", "https://board.example.com/alive", status="DRAFT")
            dead_id = lenv.insert_row("DeadCo", "Dev", "https://board.example.com/dead", status="DRAFT")

            def _mock_get(url, **kwargs):
                if url.endswith("/alive"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/ok">Apply Now</a>')
                if url.endswith("/dead"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/gone">Jetzt bewerben</a>')
                if url.endswith("/ok"):
                    return make_mock_response(url, 200, "<form><input name='name'></form>")
                return make_mock_response(url, 404, "Not Found")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                report = lenv.run_cleanup(dry_run=False, pass_db_path=True)

            self.assertEqual(report["status"], "ok")
            self.assertEqual(report["checked"], 2)
            self.assertEqual(report["removed_count"], 1)
            self.assertEqual([r["id"] for r in report["removed"]], [dead_id])
            remaining = lenv.fetch_all_rows()
            self.assertEqual([r["id"] for r in remaining], [alive_id])


class TestF5SafeGuardrails(unittest.TestCase):
    """F5: Safe Guardrails (mailto, auth walls, 401/403/429/503, timeouts, DRAFT-only deletion)."""

    def test_mailto_apply_link_kept_alive_without_http_probe(self):
        hop1_html = '<html><body><a href="mailto:jobs@example.com?subject=Werkstudent">Jetzt bewerben</a></body></html>'
        with patch("harness.check_links.requests.get", return_value=make_mock_response("https://board.example.com/1", 200, hop1_html)) as mock_get:
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 1, "company": "MailCo", "position": "Dev",
                "job_url": "https://board.example.com/1", "status": "DRAFT",
            })
        self.assertFalse(is_dead)
        self.assertEqual(mock_get.call_count, 1)

    def test_hop2_auth_wall_url_or_login_gate_kept_alive(self):
        hop1_html = '<html><body><a href="https://www.xing.com/login?redirect=job123">Jetzt bewerben</a></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 404, "Should not mark auth redirect dead")

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 2, "company": "XingCo", "position": "Dev",
                "job_url": "https://board.example.com/2", "status": "DRAFT",
            })
        self.assertFalse(is_dead)

    def test_hop2_bot_protection_403_429_503_kept_alive(self):
        hop1_html = '<html><body><a href="https://protected.example.com/apply">Apply</a></body></html>'
        for code in (403, 429, 503):
            def _mock_get(url, _code=code, **kwargs):
                if "board.example.com" in url:
                    return make_mock_response(url, 200, hop1_html)
                return make_mock_response(url, _code, "Blocked")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": code, "company": "BotCo", "position": "Dev",
                    "job_url": "https://board.example.com/job", "status": "DRAFT",
                })
            self.assertFalse(is_dead, f"Hop-2 HTTP {code} must be kept alive")

    def test_non_draft_statuses_never_deleted_even_if_url_404(self):
        with IsolatedLinksEnv() as lenv:
            for idx, st in enumerate(("APPLIED", "FIRST_ROUND", "TECH_INTERVIEW", "OFFER", "REJECTED"), start=1):
                lenv.insert_row(f"Co{idx}", "Dev", f"https://board.example.com/dead/{idx}", status=st)

            with patch("harness.check_links.requests.get", return_value=make_mock_response("https://x", 404, "Not Found")):
                report = lenv.run_cleanup(dry_run=False, pass_db_path=True)

            self.assertEqual(report["checked"], 0)
            self.assertEqual(report["removed_count"], 0)
            self.assertEqual(len(lenv.fetch_all_rows()), 5)

    def test_hop2_network_timeout_kept_alive(self):
        import requests as req_mod
        hop1_html = '<html><body><a href="https://slow-ats.example.com/apply">Apply Now</a></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            raise req_mod.Timeout("Hop 2 timed out")

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 9, "company": "SlowCo", "position": "Dev",
                "job_url": "https://board.example.com/9", "status": "DRAFT",
            })
        self.assertFalse(is_dead)

    def test_dry_run_reports_dead_drafts_without_deleting(self):
        with IsolatedLinksEnv() as lenv:
            lenv.insert_row("DeadDry", "Dev", "https://board.example.com/dead", status="DRAFT")
            with patch("harness.check_links.requests.get", return_value=make_mock_response("https://board.example.com/dead", 404, "Not Found")):
                report = lenv.run_cleanup(dry_run=True, pass_db_path=True)
            self.assertTrue(report["dry_run"])
            self.assertEqual(report["removed_count"], 1)
            self.assertEqual(len(lenv.fetch_all_rows()), 1)


class TestF6ExtensionSelectorAndTabMatch(unittest.TestCase):
    """F6: Extension Application Selector (#appSelect) & Tab Auto-Match."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_popup_html_contains_app_select_and_match_badge(self):
        html = (PROJECT_ROOT / "chrome_extension" / "popup.html").read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        self.assertIsNotNone(soup.select_one("select#appSelect"), "popup.html must define <select id='appSelect'>")
        self.assertIsNotNone(soup.select_one("#matchBadge"), "popup.html must define #matchBadge")
        self.assertIsNotNone(soup.select_one("#fillBtn"))
        self.assertIsNotNone(soup.select_one("#markDoneBtn"))

    def test_match_application_to_tab_exact_url_match(self):
        apps = [
            {"id": 3, "company": "Gamma", "position": "Dev", "status": "Entwurf", "job_url": "https://gamma.example.com/1"},
            {"id": 2, "company": "Beta", "position": "Data", "status": "Entwurf", "job_url": "https://boards.greenhouse.io/beta/jobs/42"},
        ]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://boards.greenhouse.io/beta/jobs/42', 'Application Form')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, 2)

    def test_match_application_to_tab_company_name_in_title_and_url(self):
        apps = [
            {"id": 11, "company": "Old Corp", "position": "Intern", "status": "Entwurf", "job_url": "https://old.example.com"},
            {"id": 10, "company": "Acme Robotics GmbH", "position": "Werkstudent", "status": "Entwurf", "job_url": "https://stepstone.de/jobs/1"},
        ]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/acme-robotics/jobs/99', 'Werkstudent bei Acme Robotics')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, 10)

    def test_match_application_to_tab_prefers_draft_over_applied_or_rejected(self):
        apps = [
            {"id": 20, "company": "Acme GmbH", "position": "Role A", "status": "Beworben", "job_url": "https://join.com/acme/1"},
            {"id": 19, "company": "Acme GmbH", "position": "Role B", "status": "Entwurf", "job_url": "https://stepstone.de/acme/2"},
        ]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/acme/jobs/77', 'Acme GmbH Application')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, 19)

    def test_popup_js_guards_top_level_chrome_init_for_standalone_import(self):
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body><div id='app'>No popup DOM here</div></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [], f"Standalone load of popup.js produced errors: {errors}")
            types = page.evaluate("() => ({ fill: typeof autofillInPage, match: typeof matchApplicationToTab })")
        self.assertEqual(types["fill"], "function")
        self.assertEqual(types["match"], "function")

    def test_popup_ui_loads_applications_selects_match_and_fills_via_selected_id(self):
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="Beta AG", position="Backend Werkstudent", job_url="https://join.com/companies/beta/jobs/1", hourly_wage=20.0)
            a2 = env.seed_application(company="Stale Co", position="Other Role", job_url="https://other.example.com/2", hourly_wage=15.0)
            env.client.post(f"/api/apply-kit/select/{a2['id']}")

            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/beta/jobs/1",
                tab_title="Bewerbung bei Beta AG",
            ) as (popup_page, _, captured_scripts, popup_errors):
                self.assertEqual(popup_errors, [])
                selected_val = popup_page.locator("#appSelect").input_value()
                self.assertEqual(selected_val, str(a1["id"]))
                self.assertTrue(len(popup_page.locator("#matchBadge").inner_text().strip()) > 0)

                # Switch dropdown manually to Stale Co (a2) and click Fill
                popup_page.locator("#appSelect").select_option(str(a2["id"]))
                popup_page.wait_for_timeout(200)
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(300)

            self.assertGreaterEqual(len(captured_scripts), 1)
            sent_kit = captured_scripts[-1]["args"][0]
            self.assertEqual(sent_kit["app_id"], a2["id"])
            self.assertEqual(sent_kit["company"], "Stale Co")


class TestF7ExtendedAutofillAndWidgets(unittest.TestCase):
    """F7: Extended Autofill Matchers & Widget Support (14 R3 fields, select, radio, combobox, files)."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_autofill_all_core_and_14_r3_text_and_select_fields(self):
        kit = build_kit_from_profile()
        p = kit["profile"]
        html = """
        <form id="f">
          <label for="fn">First Name</label><input id="fn" type="text">
          <label for="ln">Last Name</label><input id="ln" type="text">
          <label for="em">Email</label><input id="em" type="email">
          <label for="ph">Phone</label><input id="ph" type="tel">
          <label for="st">Street</label><input id="st" type="text">
          <label for="zp">Postal Code</label><input id="zp" type="text">
          <label for="ct">City</label><input id="ct" type="text">
          <label for="gh">GitHub</label><input id="gh" type="url">
          <label for="pf">Portfolio Website</label><input id="pf" type="url">
          <label for="li">LinkedIn URL</label><input id="li" type="url">
          <label for="sal">Salutation</label>
          <select id="sal"><option value="">--</option><option value="Frau">Frau</option><option value="Herr">Herr</option></select>
          <label for="gen">Gender</label>
          <select id="gen"><option value="">--</option><option value="Weiblich">Weiblich</option><option value="Männlich">Männlich</option></select>
          <label for="cnt">Country</label>
          <select id="cnt"><option value="">--</option><option value="France">France</option><option value="Germany">Germany</option></select>
          <label for="cit">Citizenship</label>
          <select id="cit"><option value="">--</option><option value="Other">Other</option><option value="Deutsch">Deutsch</option></select>
          <label for="pob">Place of Birth</label><input id="pob" type="text">
          <label for="wa">Work Authorization</label>
          <select id="wa"><option value="">--</option><option value="Ja">Ja</option><option value="Nein">Nein</option></select>
          <label for="itar">US Person (ITAR)</label>
          <select id="itar"><option value="">--</option><option value="Ja">Ja</option><option value="Nein">Nein</option></select>
          <label for="rel">Willing to Relocate</label>
          <select id="rel"><option value="">--</option><option value="Ja">Ja</option><option value="Nein">Nein</option></select>
          <label for="grad">Expected Graduation</label><input id="grad" type="text">
          <label for="hrs">Weekly Hours</label><input id="hrs" type="number">
          <label for="uni">University</label><input id="uni" type="text">
          <label for="deg">Degree</label><input id="deg" type="text">
          <label for="sem">Semester</label><input id="sem" type="text">
          <label for="cov">Cover Letter</label><textarea id="cov"></textarea>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => {
                const ids = ['fn','ln','em','ph','st','zp','ct','gh','pf','li','sal','gen','cnt','cit','pob','wa','itar','rel','grad','hrs','uni','deg','sem','cov'];
                return Object.fromEntries(ids.map(id => [id, document.getElementById(id).value]));
            }""")
        self.assertGreaterEqual(res["filled"], 20)
        self.assertEqual(vals["fn"], p["first_name"])
        self.assertEqual(vals["ln"], p["last_name"])
        self.assertEqual(vals["em"], p["apply_email"])
        self.assertEqual(vals["ph"], p["phone"])
        self.assertEqual(vals["st"], p["street"])
        self.assertEqual(vals["zp"], p["zip"])
        self.assertEqual(vals["ct"], p["city"])
        self.assertEqual(vals["gh"], p["github_url"])
        self.assertEqual(vals["pf"], p["portfolio_url"])
        self.assertEqual(vals["li"], p["linkedin_url"])
        self.assertEqual(vals["sal"], p["salutation"])
        self.assertEqual(vals["gen"], p["gender"])
        self.assertEqual(vals["cnt"], p["country"])
        self.assertEqual(vals["cit"], p["citizenship"])
        self.assertEqual(vals["pob"], p["place_of_birth"])
        self.assertEqual(vals["wa"], p["work_authorization"])
        self.assertEqual(vals["itar"], p["us_person_itar"])
        self.assertEqual(vals["rel"], p["willing_to_relocate"])
        self.assertEqual(vals["grad"], p["expected_graduation"])
        self.assertEqual(vals["hrs"], p["weekly_hours_num"])
        self.assertEqual(vals["uni"], p["university"])
        self.assertEqual(vals["deg"], p["degree"])
        self.assertEqual(vals["sem"], p["semester"])
        self.assertEqual(vals["cov"], kit["cover_letter_text"])

    def test_autofill_radio_groups_and_sponsorship_inversion(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <fieldset><legend>Anrede</legend>
            <label><input type="radio" name="sal" value="Frau"> Frau</label>
            <label><input type="radio" name="sal" value="Herr"> Herr</label>
          </fieldset>
          <fieldset><legend>Geschlecht</legend>
            <label><input type="radio" name="gen" value="Female"> Female</label>
            <label><input type="radio" name="gen" value="Male"> Male</label>
          </fieldset>
          <fieldset><legend>Do you require visa sponsorship?</legend>
            <label><input type="radio" name="spons" value="Yes"> Yes</label>
            <label><input type="radio" name="spons" value="No"> No</label>
          </fieldset>
          <fieldset><legend>Are you willing to relocate?</legend>
            <label><input type="radio" name="reloc" value="Yes"> Yes</label>
            <label><input type="radio" name="reloc" value="No"> No</label>
          </fieldset>
          <fieldset><legend>US Person / ITAR</legend>
            <label><input type="radio" name="itar" value="Yes"> Yes</label>
            <label><input type="radio" name="itar" value="No"> No</label>
          </fieldset>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            checked = page.evaluate("""() => {
                const names = ['sal','gen','spons','reloc','itar'];
                return Object.fromEntries(names.map(n => {
                    const el = document.querySelector(`input[name="${n}"]:checked`);
                    return [n, el ? el.value : null];
                }));
            }""")
        self.assertEqual(checked["sal"], "Herr")
        self.assertEqual(checked["gen"], "Male")
        self.assertEqual(checked["spons"], "No")  # Inverted from work_authorization="Ja"
        self.assertEqual(checked["reloc"], "No")
        self.assertEqual(checked["itar"], "No")

    def test_autofill_role_combobox_with_async_listbox_portal(self):
        kit = build_kit_from_profile()
        html = """
        <div>
          <label id="lbl-country">Country</label>
          <div id="cb-country" role="combobox" aria-labelledby="lbl-country" aria-expanded="false" tabindex="0">Select...</div>
        </div>
        <div>
          <label id="lbl-uni">University</label>
          <input id="cb-uni" role="combobox" aria-labelledby="lbl-uni" aria-expanded="false">
        </div>
        <div id="portal-root"></div>
        <script>
          function attachPortal(triggerId, options) {
            const el = document.getElementById(triggerId);
            el.addEventListener('click', () => {
              setTimeout(() => {
                const root = document.getElementById('portal-root');
                root.innerHTML = '';
                const lb = document.createElement('div');
                lb.setAttribute('role', 'listbox');
                options.forEach(optText => {
                  const opt = document.createElement('div');
                  opt.setAttribute('role', 'option');
                  opt.textContent = optText;
                  opt.addEventListener('click', () => {
                    if (el.tagName === 'INPUT') el.value = optText;
                    else el.textContent = optText;
                    el.setAttribute('data-selected', optText);
                    root.innerHTML = '';
                  });
                  lb.appendChild(opt);
                });
                root.appendChild(lb);
              }, 20);
            });
          }
          attachPortal('cb-country', ['Austria', 'Deutschland', 'Switzerland']);
          attachPortal('cb-uni', ['LMU München', 'Technische Universität Berlin', 'RWTH Aachen']);
        </script>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            selected = page.evaluate("""() => ({
                country: document.getElementById('cb-country').getAttribute('data-selected'),
                uni: document.getElementById('cb-uni').getAttribute('data-selected'),
            })""")
        self.assertEqual(selected["country"], "Deutschland")
        self.assertEqual(selected["uni"], "Technische Universität Berlin")

    def test_autofill_bilingual_synonyms_and_german_umlaut_compounds(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label for="t1">Telefonnummer</label><input id="t1" type="text">
          <label for="t2">Verfügbarkeit</label><input id="t2" type="text">
          <label for="t3">Eintrittsdatum</label><input id="t3" type="text">
          <label for="t4">Über mich</label><textarea id="t4"></textarea>
          <label for="s1">Salutation</label>
          <select id="s1"><option value="">-</option><option value="Ms">Ms</option><option value="Mr">Mr</option></select>
          <label for="s2">Gender</label>
          <select id="s2"><option value="">-</option><option value="Female">Female</option><option value="Male">Male</option></select>
          <label for="s3">Authorized to work</label>
          <select id="s3"><option value="">-</option><option value="No">No</option><option value="Yes">Yes</option></select>
          <label for="s4">Nationality</label>
          <select id="s4"><option value="">-</option><option value="French">French</option><option value="German">German</option></select>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                t1: document.getElementById('t1').value,
                t2: document.getElementById('t2').value,
                t3: document.getElementById('t3').value,
                t4: document.getElementById('t4').value,
                s1: document.getElementById('s1').value,
                s2: document.getElementById('s2').value,
                s3: document.getElementById('s3').value,
                s4: document.getElementById('s4').value,
            })""")
        self.assertEqual(vals["t1"], kit["profile"]["phone"])
        self.assertTrue(len(vals["t2"]) > 0)
        self.assertTrue(len(vals["t3"]) > 0)
        self.assertEqual(vals["t4"], kit["cover_letter_text"])
        self.assertEqual(vals["s1"], "Mr")
        self.assertEqual(vals["s2"], "Male")
        self.assertEqual(vals["s3"], "Yes")
        self.assertEqual(vals["s4"], "German")

    def test_autofill_multi_wrapper_react_divs_and_aria_labelledby(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <div class="field-group">
            <span id="l-li">LinkedIn Profil</span>
            <div class="w1"><div class="w2"><div class="w3"><input aria-labelledby="l-li" id="i-li" type="url"></div></div></div>
          </div>
          <div class="field-group">
            <div><span>Wohnort</span></div>
            <div class="w1"><div class="w2"><div class="w3"><input id="i-city" type="text"></div></div></div>
          </div>
          <div class="field-group">
            <div><span>GitHub</span></div>
            <div class="w1"><div class="w2"><input id="i-gh" type="url"></div></div>
          </div>
          <div class="field-group">
            <div><span>Personal Website</span></div>
            <div class="w1"><div class="w2"><input id="i-pf" type="url"></div></div>
          </div>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                li: document.getElementById('i-li').value,
                city: document.getElementById('i-city').value,
                gh: document.getElementById('i-gh').value,
                pf: document.getElementById('i-pf').value,
            })""")
        self.assertEqual(vals["li"], kit["profile"]["linkedin_url"])
        self.assertEqual(vals["city"], kit["profile"]["city"])
        self.assertEqual(vals["gh"], kit["profile"]["github_url"])
        self.assertEqual(vals["pf"], kit["profile"]["portfolio_url"])

    def test_autofill_file_inputs_including_join_other_slot_fallback(self):
        kit = build_kit_from_profile()
        pdfs = {"cv": MINIMAL_PDF_B64, "cover": MINIMAL_PDF_B64, "transcript": MINIMAL_PDF_B64}
        join_html = """
        <form>
          <div><label for="f-cv">Lebenslauf / CV</label><input id="f-cv" type="file"></div>
          <div><label for="f-other">Weitere Dokumente / Other</label><input id="f-other" type="file" multiple></div>
        </form>
        """
        with self.chrome.autofill_session(join_html, kit, pdfs, False, True) as (res, page, errors):
            self.assertEqual(errors, [])
            counts = page.evaluate("""() => ({
                cv: document.getElementById('f-cv').files.length,
                other: document.getElementById('f-other').files.length,
            })""")
        self.assertEqual(counts["cv"], 1)
        self.assertGreaterEqual(counts["other"], 1)
        self.assertGreaterEqual(res["filesAttached"], 2)


class TestF8ProgrammaticVerificationContract(unittest.TestCase):
    """F8: Programmatic Unit, API, DOM & Privacy Verification Contracts."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_autofill_in_page_is_100_percent_self_contained_serialized(self):
        kit = build_kit_from_profile()
        pdfs = {"cv": MINIMAL_PDF_B64, "cover": MINIMAL_PDF_B64, "transcript": MINIMAL_PDF_B64}
        html = """
        <form>
          <label for="fn">Vorname</label><input id="fn" type="text">
          <label for="sal">Anrede</label>
          <select id="sal"><option value="">-</option><option value="Herr">Herr</option></select>
          <label for="cv">CV</label><input id="cv" type="file">
        </form>
        """
        with self.chrome.autofill_session(html, kit, pdfs, True, True, serialized_only=True) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("() => ({ fn: document.getElementById('fn').value, sal: document.getElementById('sal').value, cv: document.getElementById('cv').files.length })")
        self.assertEqual(vals["fn"], kit["profile"]["first_name"])
        self.assertEqual(vals["sal"], kit["profile"]["salutation"])
        self.assertEqual(vals["cv"], 1)
        self.assertGreaterEqual(res["filled"], 2)
        self.assertEqual(res["filesAttached"], 1)

    def test_check_links_module_exports_contract_signatures(self):
        sig_single = inspect.signature(check_links_mod.check_single_url)
        self.assertIn("row", sig_single.parameters)
        sig_cleanup = inspect.signature(check_links_mod.cleanup_dead_drafts)
        self.assertIn("dry_run", sig_cleanup.parameters)
        self.assertIn("db_path", sig_cleanup.parameters)

    def test_backend_api_openapi_exposes_required_endpoints(self):
        paths = main_mod.app.openapi()["paths"]
        for expected in (
            "/api/applications",
            "/api/apply-kit/active",
            "/api/apply-kit/{app_id}",
            "/api/apply-kit/select/{app_id}",
            "/api/applications/check-links",
        ):
            self.assertIn(expected, paths, f"OpenAPI missing required endpoint {expected}")

    def test_playwright_headless_chrome_available_and_functional(self):
        with self.chrome.new_page() as (page, errors):
            page.set_content("<input id='probe' value=''>")
            page.locator("#probe").fill("ok")
            self.assertEqual(page.locator("#probe").input_value(), "ok")
            self.assertEqual(errors, [])

    def test_e2e_test_files_have_no_hardcoded_home_paths(self):
        e2e_dir = PROJECT_ROOT / "tests" / "e2e"
        violations = []
        for py_file in sorted(e2e_dir.glob("*.py")):
            rel = py_file.relative_to(PROJECT_ROOT).as_posix()
            text = py_file.read_text(encoding="utf-8")
            violations.extend(scan_text_for_privacy_violations(text, rel, allow_example_phone=True))
        self.assertEqual(violations, [], f"Test suite privacy violations: {violations}")

    def test_live_db_and_active_apply_untouched_by_test_helpers(self):
        live_db = PROJECT_ROOT / "applications.db"
        live_active = PROJECT_ROOT / "harness" / ".active_apply.json"
        db_before = (live_db.stat().st_mtime_ns, live_db.stat().st_size) if live_db.exists() else None
        active_before = live_active.read_bytes() if live_active.exists() else None

        with IsolatedBackendEnv() as env:
            app = env.seed_application(company="Isolation Probe")
            env.client.post(f"/api/apply-kit/select/{app['id']}")
        with IsolatedLinksEnv() as lenv:
            lenv.insert_row("Link Probe", "Dev", "https://board.example.com/1")

        db_after = (live_db.stat().st_mtime_ns, live_db.stat().st_size) if live_db.exists() else None
        active_after = live_active.read_bytes() if live_active.exists() else None
        self.assertEqual(db_before, db_after)
        self.assertEqual(active_before, active_after)


if __name__ == "__main__":
    unittest.main()
