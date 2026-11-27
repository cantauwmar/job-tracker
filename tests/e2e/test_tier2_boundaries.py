import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

import harness.check_links as check_links_mod
from tests.e2e.helpers import (
    ALL_R3_PROFILE_KEYS,
    MINIMAL_PDF_B64,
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


class TestF1Boundaries(unittest.TestCase):
    """F1 Boundary & Edge Cases."""

    def test_missing_r3_fields_in_profile_default_to_empty_strings(self):
        with IsolatedBackendEnv() as env:
            for k in ALL_R3_PROFILE_KEYS:
                env.profile.pop(k, None)
            env.seed_application()
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            profile = resp.json()["profile"]
            for k in ALL_R3_PROFILE_KEYS:
                self.assertIn(k, profile)
                self.assertEqual(profile[k], "")

    def test_missing_both_apply_email_and_email_returns_empty_string(self):
        with IsolatedBackendEnv(profile_overrides={"apply_email": "", "email": ""}) as env:
            env.seed_application()
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            profile = resp.json()["profile"]
            self.assertEqual(profile["apply_email"], "")
            self.assertEqual(profile["email"], "")

    def test_wage_german_comma_decimal_range_and_non_numeric_notes(self):
        with IsolatedBackendEnv() as env:
            a_range = env.seed_application(company="RangeCo", hourly_wage=None, notes="Spanne: 16,50 – 19,50 €/Std")
            a_text = env.seed_application(company="TextCo", hourly_wage=None, notes="Nach Vereinbarung")
            r_range = env.client.get(f"/api/apply-kit/{a_range['id']}").json()
            r_text = env.client.get(f"/api/apply-kit/{a_text['id']}").json()
            self.assertEqual(r_range["expected_wage_num"], "19")
            self.assertEqual(r_text["expected_wage_num"], "18")
            self.assertEqual(r_text["expected_wage_text"], "18 €/h")

    def test_wage_explicit_integer_and_decimal_formatting(self):
        with IsolatedBackendEnv() as env:
            a_int = env.seed_application(company="IntCo", hourly_wage=20.0)
            a_dec = env.seed_application(company="DecCo", hourly_wage=17.25)
            r_int = env.client.get(f"/api/apply-kit/{a_int['id']}").json()
            r_dec = env.client.get(f"/api/apply-kit/{a_dec['id']}").json()
            self.assertEqual(r_int["expected_wage_num"], "20")
            self.assertEqual(r_int["expected_wage_text"], "20 €/h")
            self.assertEqual(r_dec["expected_wage_num"], "17.25")
            self.assertEqual(r_dec["expected_wage_text"], "17.25 €/h")

    def test_unicode_umlauts_and_special_chars_preserved_in_profile_payload(self):
        overrides = {
            "street": "Grüne Straße 42a",
            "city": "München",
            "place_of_birth": "Köln-Düsseldorf",
            "university": "Universität Würzburg",
        }
        with IsolatedBackendEnv(profile_overrides=overrides) as env:
            env.seed_application()
            profile = env.client.get("/api/apply-kit/active").json()["profile"]
            for k, v in overrides.items():
                self.assertEqual(profile[k], v)

    def test_missing_transcript_pdf_on_disk_yields_none_url_and_filename(self):
        with IsolatedBackendEnv(profile_overrides={"transcript_pdf": "nonexistent/missing.pdf"}) as env:
            env.seed_application()
            data = env.client.get("/api/apply-kit/active").json()
            self.assertIsNone(data["transcript_url"])
            self.assertIsNone(data["transcript_filename"])


class TestF2Boundaries(unittest.TestCase):
    """F2 Boundary & Edge Cases."""

    def test_stale_active_apply_id_falls_back_to_latest_app_instead_of_404(self):
        with IsolatedBackendEnv() as env:
            env.seed_application(company="Older Co")
            newest = env.seed_application(company="Newest Co")
            env.active_apply_file.write_text(json.dumps({"app_id": 999999}), encoding="utf-8")

            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200, "Stale .active_apply.json must fall back instead of 404")
            self.assertEqual(resp.json()["app_id"], newest["id"])

    def test_corrupt_active_apply_json_falls_back_to_latest_app(self):
        with IsolatedBackendEnv() as env:
            newest = env.seed_application(company="Survivor GmbH")
            env.active_apply_file.write_text("{corrupt-json!!", encoding="utf-8")

            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["app_id"], newest["id"])

    def test_empty_db_returns_404_for_active_kit_and_empty_list(self):
        with IsolatedBackendEnv() as env:
            self.assertEqual(env.client.get("/api/applications").json(), [])
            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 404)

    def test_get_apply_kit_nonexistent_id_404_and_invalid_type_422(self):
        with IsolatedBackendEnv() as env:
            self.assertEqual(env.client.get("/api/apply-kit/888888").status_code, 404)
            self.assertEqual(env.client.get("/api/apply-kit/not_an_int").status_code, 422)

    def test_post_select_nonexistent_id_404_does_not_overwrite_active_file(self):
        with IsolatedBackendEnv() as env:
            valid = env.seed_application(company="Valid Co")
            env.client.post(f"/api/apply-kit/select/{valid['id']}")
            bad = env.client.post("/api/apply-kit/select/777777")
            self.assertEqual(bad.status_code, 404)
            self.assertEqual(env.client.get("/api/apply-kit/active").json()["app_id"], valid["id"])

    def test_deleting_selected_app_causes_active_kit_fallback_to_next_app(self):
        with IsolatedBackendEnv() as env:
            first = env.seed_application(company="First Co")
            second = env.seed_application(company="Second Co")
            env.client.post(f"/api/apply-kit/select/{second['id']}")
            self.assertEqual(env.client.delete(f"/api/applications/{second['id']}").status_code, 204)

            resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["app_id"], first["id"])


class TestF3Boundaries(unittest.TestCase):
    """F3 Boundary & Privacy Edge Cases."""

    def test_master_pdf_returns_404_when_master_dir_empty_or_missing(self):
        with IsolatedBackendEnv(create_master_pdfs=False) as env:
            self.assertEqual(env.client.get("/api/apply-kit/master/cv").status_code, 404)
            self.assertEqual(env.client.get("/api/apply-kit/master/cover").status_code, 404)

    def test_master_pdf_invalid_doc_type_rejected_without_path_traversal(self):
        with IsolatedBackendEnv() as env:
            resp = env.client.get("/api/apply-kit/master/..%2F..%2F.env")
            self.assertIn(resp.status_code, (400, 404))
            resp2 = env.client.get("/api/apply-kit/master/unknown")
            self.assertIn(resp2.status_code, (400, 404))

    def test_transcript_endpoint_returns_404_when_unconfigured_or_missing_file(self):
        with IsolatedBackendEnv(profile_overrides={"transcript_pdf": ""}) as env:
            self.assertEqual(env.client.get("/api/apply-kit/transcript").status_code, 404)
        with IsolatedBackendEnv(profile_overrides={"transcript_pdf": "missing/file.pdf"}) as env:
            self.assertEqual(env.client.get("/api/apply-kit/transcript").status_code, 404)

    def test_privacy_grep_all_tracked_files_for_phones_emails_keys_paths(self):
        violations = []
        for path in git_tracked_files():
            if not path.exists() or path.is_dir():
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            violations.extend(scan_text_for_privacy_violations(text, rel))
        self.assertEqual(violations, [], f"Tracked file privacy scan failed: {violations}")

    def test_profile_example_json_has_synthetic_data_and_all_r3_keys(self):
        prof = load_synthetic_profile()
        self.assertEqual(prof["name"], "Max Mustermann")
        self.assertTrue(prof["email"].endswith("@example.com"))
        for k in ALL_R3_PROFILE_KEYS:
            self.assertIn(k, prof)
            self.assertIsInstance(prof[k], str)
            self.assertTrue(len(prof[k]) > 0)

    def test_untracked_tailor_py_contains_no_hardcoded_home_paths_or_personal_pdf_prefix(self):
        tailor_path = PROJECT_ROOT / "harness" / "tailor.py"
        if not tailor_path.exists():
            self.skipTest("harness/tailor.py not present")
        src = tailor_path.read_text(encoding="utf-8")
        self.assertEqual(scan_text_for_privacy_violations(src, "harness/tailor.py"), [])
        self.assertIsNone(
            re.search(r'"[A-Z][a-z]+_[A-Z][a-z]+_(?:Anschreiben|CV)_', src),
            "harness/tailor.py must not hardcode personal name prefixes in output PDF filenames",
        )


class TestF4Boundaries(unittest.TestCase):
    """F4 2-Hop Dead-Link Boundary Cases."""

    def test_empty_or_none_job_url_returns_alive_without_http_call(self):
        with patch("harness.check_links.requests.get") as mock_get:
            for val in ("", None):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": 1, "company": "NoUrl", "position": "Dev", "job_url": val, "status": "DRAFT",
                })
                self.assertFalse(is_dead)
            self.assertEqual(mock_get.call_count, 0)

    def test_relative_hop2_apply_url_resolved_against_hop1_final_url(self):
        hop1_html = '<html><body><a href="/external/jobs/42/apply">Jetzt bewerben</a></body></html>'

        def _mock_get(url, **kwargs):
            if url == "https://board.example.com/posting/1":
                return make_mock_response(url, 200, hop1_html, final_url="https://board.example.com/posting/1")
            if url == "https://board.example.com/external/jobs/42/apply":
                return make_mock_response(url, 404, "Gone")
            raise AssertionError(f"Unexpected URL probed: {url}")

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 2, "company": "RelCo", "position": "Dev",
                "job_url": "https://board.example.com/posting/1", "status": "DRAFT",
            })
        self.assertTrue(is_dead)

    def test_stepstone_search_redirect_without_stellenangebote_marked_dead(self):
        with patch(
            "harness.check_links.requests.get",
            return_value=make_mock_response(
                "https://www.stepstone.de/stellenangebote--Dev--123.html",
                200,
                "<html><body>Search results</body></html>",
                final_url="https://www.stepstone.de/jobs/werkstudent-it.html",
            ),
        ):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 3, "company": "StepCo", "position": "Dev",
                "job_url": "https://www.stepstone.de/stellenangebote--Dev--123.html", "status": "DRAFT",
            })
        self.assertTrue(is_dead)

    def test_expired_phrase_beyond_4000_chars_after_script_tags_detected_dead(self):
        hop1_html = '<html><body><a href="https://ats.example.com/apply/deep">Apply</a></body></html>'
        big_script = "<script>" + ("var x = 1; " * 600) + "</script>"
        padding = "<p>" + ("Job description filler text. " * 200) + "</p>"
        hop2_html = f"<html><head>{big_script}</head><body>{padding}<div>This job has been closed.</div></body></html>"

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 200, hop2_html)

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 4, "company": "DeepCo", "position": "Dev",
                "job_url": "https://board.example.com/4", "status": "DRAFT",
            })
        self.assertTrue(is_dead)

    def test_hop2_empty_or_non_html_200_body_kept_alive(self):
        hop1_html = '<html><body><a href="https://ats.example.com/apply/empty">Apply</a></body></html>'

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 200, "", headers={"Content-Type": "application/octet-stream"})

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 5, "company": "EmptyCo", "position": "Dev",
                "job_url": "https://board.example.com/5", "status": "DRAFT",
            })
        self.assertFalse(is_dead)

    def test_non_http_anchors_hash_javascript_tel_ignored_safely(self):
        hop1_html = (
            '<html><body>'
            '<a href="#apply-section">Jetzt bewerben</a>'
            '<a href="javascript:void(0)">Apply Now</a>'
            '<a href="tel:+15550100">Anrufen</a>'
            '<p>Active posting description.</p>'
            '</body></html>'
        )
        with patch("harness.check_links.requests.get", return_value=make_mock_response("https://board.example.com/6", 200, hop1_html)) as mock_get:
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 6, "company": "AnchorCo", "position": "Dev",
                "job_url": "https://board.example.com/6", "status": "DRAFT",
            })
        self.assertFalse(is_dead)
        self.assertEqual(mock_get.call_count, 1)


class TestF5Boundaries(unittest.TestCase):
    """F5 Safe Guardrail Boundary Cases."""

    def test_hop1_bot_protection_403_429_503_kept_alive(self):
        for code in (403, 429, 503):
            with patch("harness.check_links.requests.get", return_value=make_mock_response("https://board.example.com/1", code, "Rate limited")):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": code, "company": "Guard1", "position": "Dev",
                    "job_url": "https://board.example.com/1", "status": "DRAFT",
                })
            self.assertFalse(is_dead, f"Hop-1 HTTP {code} must stay alive")

    def test_hop2_unauthorized_and_rate_limit_401_403_429_503_kept_alive(self):
        hop1_html = '<html><body><a href="https://ats.example.com/apply/protected">Apply</a></body></html>'
        for code in (401, 403, 429, 503):
            def _mock_get(url, _code=code, **kwargs):
                if "board.example.com" in url:
                    return make_mock_response(url, 200, hop1_html)
                return make_mock_response(url, _code, "Access Denied")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": code, "company": "Guard2", "position": "Dev",
                    "job_url": "https://board.example.com/2", "status": "DRAFT",
                })
            self.assertFalse(is_dead, f"Hop-2 HTTP {code} must stay alive")

    def test_hop2_redirect_to_login_or_signin_url_kept_alive(self):
        hop1_html = '<html><body><a href="https://ats.example.com/apply/redirect">Apply</a></body></html>'
        for login_url in (
            "https://www.stepstone.de/login?returnUrl=/apply",
            "https://www.linkedin.com/uas/login",
            "https://accounts.example.com/signin",
            "https://portal.example.com/anmelden",
        ):
            def _mock_get(url, _target=login_url, **kwargs):
                if "board.example.com" in url:
                    return make_mock_response(url, 200, hop1_html)
                return make_mock_response(url, 200, "<html><body>Please sign in</body></html>", final_url=_target)

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": 10, "company": "AuthRedirectCo", "position": "Dev",
                    "job_url": "https://board.example.com/10", "status": "DRAFT",
                })
            self.assertFalse(is_dead, f"Redirect to auth gate {login_url} must stay alive")

    def test_hop2_200_login_wall_text_without_expired_phrase_kept_alive(self):
        hop1_html = '<html><body><a href="https://portal.example.com/apply/11">Bewerben</a></body></html>'
        hop2_html = "<html><body><h1>Sign in to apply</h1><p>Bitte melden Sie sich an, um fortzufahren.</p></body></html>"

        def _mock_get(url, **kwargs):
            if "board.example.com" in url:
                return make_mock_response(url, 200, hop1_html)
            return make_mock_response(url, 200, hop2_html)

        with patch("harness.check_links.requests.get", side_effect=_mock_get):
            _, _, _, is_dead, _ = check_links_mod.check_single_url({
                "id": 11, "company": "LoginWallCo", "position": "Dev",
                "job_url": "https://board.example.com/11", "status": "DRAFT",
            })
        self.assertFalse(is_dead)

    def test_hop1_connection_error_and_read_timeout_kept_alive(self):
        for exc in (requests.ConnectionError("DNS failed"), requests.ReadTimeout("Timed out")):
            with patch("harness.check_links.requests.get", side_effect=exc):
                _, _, _, is_dead, _ = check_links_mod.check_single_url({
                    "id": 12, "company": "NetErrCo", "position": "Dev",
                    "job_url": "https://board.example.com/12", "status": "DRAFT",
                })
            self.assertFalse(is_dead)

    def test_mixed_statuses_only_draft_and_entwurf_deleted_all_others_preserved(self):
        with IsolatedLinksEnv() as lenv:
            d1 = lenv.insert_row("DraftEnum", "Dev", "https://board.example.com/d1", status="DRAFT")
            d2 = lenv.insert_row("EntwurfStr", "Dev", "https://board.example.com/d2", status="Entwurf")
            kept_ids = [
                lenv.insert_row("AppliedRow", "Dev", "https://board.example.com/k1", status="APPLIED"),
                lenv.insert_row("BeworbenRow", "Dev", "https://board.example.com/k2", status="Beworben"),
                lenv.insert_row("FirstRoundRow", "Dev", "https://board.example.com/k3", status="FIRST_ROUND"),
                lenv.insert_row("TechRow", "Dev", "https://board.example.com/k4", status="TECH_INTERVIEW"),
                lenv.insert_row("OfferRow", "Dev", "https://board.example.com/k5", status="OFFER"),
                lenv.insert_row("RejectedRow", "Dev", "https://board.example.com/k6", status="REJECTED"),
            ]

            with patch("harness.check_links.requests.get", return_value=make_mock_response("https://x", 404, "Not Found")):
                report = lenv.run_cleanup(dry_run=False, pass_db_path=True)

            self.assertEqual(report["checked"], 2)
            self.assertEqual(report["removed_count"], 2)
            self.assertEqual(sorted(r["id"] for r in report["removed"]), sorted([d1, d2]))
            remaining_ids = [r["id"] for r in lenv.fetch_all_rows()]
            self.assertEqual(sorted(remaining_ids), sorted(kept_ids))


class TestF6Boundaries(unittest.TestCase):
    """F6 Extension Selector & Tab Auto-Match Boundary Cases."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_match_application_to_tab_empty_apps_returns_null(self):
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            res = page.evaluate("() => matchApplicationToTab([], 'https://join.com/acme', 'Acme')")
        self.assertIsNone(res)

    def test_match_application_to_tab_chrome_internal_or_blank_urls_returns_null(self):
        apps = [{"id": 1, "company": "Extensions Corp", "position": "Dev", "status": "Entwurf", "job_url": "https://ext.example.com"}]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            r1 = page.evaluate("({apps}) => matchApplicationToTab(apps, 'chrome://extensions', '')", {"apps": apps})
            r2 = page.evaluate("({apps}) => matchApplicationToTab(apps, '', '')", {"apps": apps})
        self.assertIsNone(r1)
        self.assertIsNone(r2)

    def test_match_application_to_tab_strips_legal_suffixes_gmbh_ag_without_short_false_positives(self):
        apps = [
            {"id": 1, "company": "AI", "position": "Dev", "status": "Entwurf", "job_url": "https://ai.example.com"},
            {"id": 2, "company": "Northstar Robotics GmbH", "position": "Intern", "status": "Entwurf", "job_url": "https://stepstone.de/1"},
        ]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/northstar-robotics/jobs/5', 'Application - Northstar Robotics')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, 2)

    def test_match_application_to_tab_umlauts_and_case_insensitive_company(self):
        apps = [
            {"id": 5, "company": "Müller & Söhne AG", "position": "Werkstudent", "status": "Entwurf", "job_url": "https://other.example.com"},
        ]
        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/jobs/123', 'Bewerbung bei MÜLLER & SÖHNE')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, 5)

    def test_popup_fill_btn_handles_backend_500_gracefully_in_status_msg(self):
        with IsolatedBackendEnv() as env:
            env.seed_application(company="Test Co", job_url="https://join.com/companies/test/jobs/1")
            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/test/jobs/1",
                tab_title="Test Co",
            ) as (popup_page, _, _, popup_errors):
                # Override /api/apply-kit/* route to simulate backend 500 on Fill click
                popup_page.route(
                    "http://127.0.0.1:8000/api/apply-kit/**",
                    lambda r: r.fulfill(status=500, body=b'{"detail":"boom"}', content_type="application/json"),
                )
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(200)
                status_txt = popup_page.locator("#statusMsg").inner_text().strip()
        self.assertEqual(popup_errors, [])
        self.assertTrue(len(status_txt) > 0)

    def test_popup_mark_done_btn_without_active_kit_shows_error_without_post(self):
        with IsolatedBackendEnv() as env:
            # Empty DB -> no active kit loaded
            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/empty/jobs/1",
                tab_title="Empty",
            ) as (popup_page, _, _, popup_errors):
                popup_page.locator("#markDoneBtn").click()
                popup_page.wait_for_timeout(150)
                status_txt = popup_page.locator("#statusMsg").inner_text().strip()
        self.assertEqual(popup_errors, [])
        self.assertTrue(len(status_txt) > 0)


class TestF7Boundaries(unittest.TestCase):
    """F7 Extended Autofill Boundary Cases."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_prefilled_disabled_and_readonly_fields_are_not_overwritten(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label for="pre">First Name</label><input id="pre" type="text" value="AlreadyFilled">
          <label for="dis">Last Name</label><input id="dis" type="text" disabled>
          <label for="ro">Email</label><input id="ro" type="email" readonly>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                pre: document.getElementById('pre').value,
                dis: document.getElementById('dis').value,
                ro: document.getElementById('ro').value,
            })""")
        self.assertEqual(res["filled"], 0)
        self.assertEqual(vals["pre"], "AlreadyFilled")
        self.assertEqual(vals["dis"], "")
        self.assertEqual(vals["ro"], "")

    def test_place_of_birth_vs_city_disambiguation_when_distinct(self):
        prof = load_synthetic_profile({"place_of_birth": "Hamburg", "city": "Berlin"})
        kit = build_kit_from_profile(profile=prof)
        html = """
        <form>
          <label for="pob">Geburtsort</label><input id="pob" type="text">
          <label for="city">Wohnort / City</label><input id="city" type="text">
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                pob: document.getElementById('pob').value,
                city: document.getElementById('city').value,
            })""")
        self.assertEqual(vals["pob"], "Hamburg")
        self.assertEqual(vals["city"], "Berlin")

    def test_linkedin_vs_github_vs_portfolio_url_no_cross_contamination(self):
        prof = load_synthetic_profile({
            "linkedin_url": "https://www.linkedin.com/in/max-example",
            "github_url": "https://github.com/max-example",
            "portfolio_url": "https://max-example.github.io",
        })
        kit = build_kit_from_profile(profile=prof)
        html = """
        <form>
          <label for="li">LinkedIn Profile URL</label><input id="li" type="url">
          <label for="gh">GitHub URL</label><input id="gh" type="url">
          <label for="pf">Personal Website / Portfolio</label><input id="pf" type="url">
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                li: document.getElementById('li').value,
                gh: document.getElementById('gh').value,
                pf: document.getElementById('pf').value,
            })""")
        self.assertEqual(vals["li"], prof["linkedin_url"])
        self.assertEqual(vals["gh"], prof["github_url"])
        self.assertEqual(vals["pf"], prof["portfolio_url"])

    def test_expected_graduation_month_input_and_weekly_hours_number_input(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label for="gm">Expected Graduation</label><input id="gm" type="month">
          <label for="gt">Voraussichtlicher Abschluss</label><input id="gt" type="text">
          <label for="wh">Wöchentliche Arbeitszeit (Stunden)</label><input id="wh" type="number">
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                gm: document.getElementById('gm').value,
                gt: document.getElementById('gt').value,
                wh: document.getElementById('wh').value,
            })""")
        self.assertEqual(vals["gm"], "2027-09")
        self.assertEqual(vals["gt"], "09/2027")
        self.assertEqual(vals["wh"], "16")

    def test_gdpr_and_consent_checkboxes_are_never_blindly_checked(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label><input id="gdpr" type="checkbox"> Ich stimme der Datenschutzerklärung (Privacy Policy / Consent) zu</label>
          <label for="fn">First Name</label><input id="fn" type="text">
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            checked = page.evaluate("() => document.getElementById('gdpr').checked")
        self.assertFalse(checked, "GDPR/privacy consent checkboxes must never be auto-checked")

    def test_file_inputs_respect_null_pdf_payloads_and_fill_flags(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label for="fn">First Name</label><input id="fn" type="text">
          <label for="cv">CV</label><input id="cv" type="file">
          <label for="tr">Transcript</label><input id="tr" type="file">
        </form>
        """
        # fillText=False, fillFiles=True, transcript missing
        with self.chrome.autofill_session(html, kit, {"cv": MINIMAL_PDF_B64, "cover": None, "transcript": None}, False, True) as (res, page, errors):
            self.assertEqual(errors, [])
            state = page.evaluate("""() => ({
                fn: document.getElementById('fn').value,
                cv: document.getElementById('cv').files.length,
                tr: document.getElementById('tr').files.length,
            })""")
        self.assertEqual(state["fn"], "")
        self.assertEqual(state["cv"], 1)
        self.assertEqual(state["tr"], 0)
        self.assertEqual(res["filled"], 0)
        self.assertEqual(res["filesAttached"], 1)


class TestF8Boundaries(unittest.TestCase):
    """F8 Verification & Stress Boundary Cases."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_autofill_on_empty_body_returns_zero_counts(self):
        kit = build_kit_from_profile()
        with self.chrome.autofill_session("<body></body>", kit, None, True, True) as (res, _, errors):
            self.assertEqual(errors, [])
        self.assertEqual(res, {"filled": 0, "filesAttached": 0})

    def test_autofill_with_empty_kit_and_empty_profile_does_not_throw(self):
        html = '<form><label for="fn">First Name</label><input id="fn" type="text"><input id="cv" type="file"></form>'
        with self.chrome.autofill_session(html, {"profile": {}}, None, True, True) as (res, _, errors):
            self.assertEqual(errors, [])
        self.assertEqual(res["filled"], 0)
        self.assertEqual(res["filesAttached"], 0)

    def test_autofill_adversarial_special_chars_quotes_angle_brackets_umlauts(self):
        prof = load_synthetic_profile({
            "first_name": 'Max "O\'Reilly" <Test>',
            "street": "Äußere Straße 99 & Co. / № 4",
        })
        kit = build_kit_from_profile(profile=prof, cover_letter_text="Text mit äöüß € & <tags> \"quotes\"")
        html = """
        <form>
          <label for="fn">First Name</label><input id="fn" type="text">
          <label for="st">Street</label><input id="st" type="text">
          <label for="cov">Cover Letter</label><textarea id="cov"></textarea>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                fn: document.getElementById('fn').value,
                st: document.getElementById('st').value,
                cov: document.getElementById('cov').value,
            })""")
        self.assertEqual(vals["fn"], prof["first_name"])
        self.assertEqual(vals["st"], prof["street"])
        self.assertEqual(vals["cov"], kit["cover_letter_text"])

    def test_autofill_css_escape_special_characters_in_element_ids(self):
        kit = build_kit_from_profile()
        html = """
        <form>
          <label for="user:profile.first[name]">Vorname</label>
          <input id="user:profile.first[name]" type="text">
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            val = page.evaluate("() => document.getElementById('user:profile.first[name]').value")
        self.assertEqual(val, kit["profile"]["first_name"])

    def test_concurrent_cleanup_dead_drafts_with_12_mixed_urls_no_sqlite_lock(self):
        with IsolatedLinksEnv() as lenv:
            dead_ids = []
            alive_ids = []
            for i in range(6):
                dead_ids.append(lenv.insert_row(f"Dead{i}", "Dev", f"https://board.example.com/dead/{i}", status="DRAFT"))
                alive_ids.append(lenv.insert_row(f"Alive{i}", "Dev", f"https://board.example.com/alive/{i}", status="DRAFT"))

            def _mock_get(url, **kwargs):
                if "/dead/" in url:
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/gone">Apply</a>')
                if "/alive/" in url:
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/ok">Apply</a>')
                if url.endswith("/gone"):
                    return make_mock_response(url, 404, "Not Found")
                return make_mock_response(url, 200, "<form><input name='email'></form>")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                report = lenv.run_cleanup(dry_run=False, pass_db_path=True)

            self.assertEqual(report["checked"], 12)
            self.assertEqual(report["removed_count"], 6)
            self.assertEqual(sorted(r["id"] for r in report["removed"]), sorted(dead_ids))
            self.assertEqual(sorted(r["id"] for r in lenv.fetch_all_rows()), sorted(alive_ids))

    def test_api_check_links_endpoint_returns_frontend_contract_keys(self):
        with IsolatedBackendEnv() as env:
            env.seed_application(company="DeadAPI", job_url="https://board.example.com/dead-api", status="Entwurf")
            env.seed_application(company="AliveAPI", job_url="https://board.example.com/alive-api", status="Entwurf")

            def _mock_get(url, **kwargs):
                if "dead-api" in url:
                    return make_mock_response(url, 404, "Not Found")
                return make_mock_response(url, 200, "<p>Open role</p>")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                resp = env.client.post("/api/applications/check-links")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["checked"], 2)
            self.assertEqual(data["removed_count"], 1)
            self.assertEqual(len(data["removed"]), 1)
            self.assertEqual(data["removed"][0]["company"], "DeadAPI")


if __name__ == "__main__":
    unittest.main()
