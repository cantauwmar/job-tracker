import unittest
from unittest.mock import patch

from tests.e2e.helpers import (
    ALL_R3_PROFILE_KEYS,
    MINIMAL_PDF_B64,
    PROJECT_ROOT,
    IsolatedBackendEnv,
    PlaywrightChromeRunner,
    git_tracked_files,
    make_mock_response,
    scan_text_for_privacy_violations,
)


class TestTier3CrossFeatureCombinations(unittest.TestCase):
    """Tier 3: Pairwise cross-feature integration tests across Backend, Check-Links, Extension & Privacy."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_f1_f2_select_application_returns_full_14_r3_profile_fields(self):
        with IsolatedBackendEnv(profile_overrides={"apply_email": "", "email": "select-fallback@example.org"}) as env:
            a1 = env.seed_application(company="SelectOne GmbH")
            env.seed_application(company="SelectTwo GmbH")

            sel = env.client.post(f"/api/apply-kit/select/{a1['id']}")
            self.assertEqual(sel.status_code, 200)
            active = env.client.get("/api/apply-kit/active")
            self.assertEqual(active.status_code, 200)

            for payload in (sel.json(), active.json()):
                self.assertEqual(payload["app_id"], a1["id"])
                self.assertEqual(payload["profile"]["apply_email"], "select-fallback@example.org")
                for key in ALL_R3_PROFILE_KEYS:
                    self.assertIn(key, payload["profile"])

    def test_f2_f5_dead_draft_cleanup_then_stale_active_kit_fallback(self):
        with IsolatedBackendEnv() as env:
            survivor = env.seed_application(company="Survivor AG", job_url="https://board.example.com/alive", status="Entwurf")
            doomed = env.seed_application(company="Doomed GmbH", job_url="https://board.example.com/dead", status="Entwurf")
            env.client.post(f"/api/apply-kit/select/{doomed['id']}")

            def _mock_get(url, **kwargs):
                if "dead" in url:
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/404">Jetzt bewerben</a>')
                if "404" in url:
                    return make_mock_response(url, 404, "Not Found")
                return make_mock_response(url, 200, "<p>Open role</p>")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                cleanup_resp = env.client.post("/api/applications/check-links")
            self.assertEqual(cleanup_resp.status_code, 200)
            self.assertEqual(cleanup_resp.json()["removed_count"], 1)

            # Now .active_apply.json points to deleted doomed["id"]; active endpoint must fall back to survivor
            active_resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(active_resp.status_code, 200)
            self.assertEqual(active_resp.json()["app_id"], survivor["id"])

    def test_f4_f5_mixed_2hop_batch_cleanup_protects_applied_auth_and_mailto(self):
        with IsolatedBackendEnv() as env:
            dead_draft = env.seed_application(company="Dead2Hop", job_url="https://board.example.com/dead2hop", status="Entwurf")
            auth_draft = env.seed_application(company="Auth403", job_url="https://board.example.com/auth403", status="Entwurf")
            mail_draft = env.seed_application(company="MailtoCo", job_url="https://board.example.com/mailto", status="Entwurf")
            applied_dead = env.seed_application(company="AppliedDead", job_url="https://board.example.com/applied404", status="Beworben")
            offer_dead = env.seed_application(company="OfferDead", job_url="https://board.example.com/offer404", status="Zusage")

            def _mock_get(url, **kwargs):
                if url.endswith("/dead2hop"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/gone">Apply</a>')
                if url.endswith("/auth403"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/cf">Apply</a>')
                if url.endswith("/mailto"):
                    return make_mock_response(url, 200, '<a href="mailto:jobs@example.com">Apply</a>')
                if url.endswith("/gone"):
                    return make_mock_response(url, 410, "Gone")
                if url.endswith("/cf"):
                    return make_mock_response(url, 403, "Cloudflare")
                return make_mock_response(url, 404, "Not Found")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                res = env.client.post("/api/applications/check-links").json()

            self.assertEqual(res["removed_count"], 1)
            self.assertEqual(res["removed"][0]["id"], dead_draft["id"])
            remaining_ids = {row["id"] for row in env.client.get("/api/applications").json()}
            self.assertEqual(remaining_ids, {auth_draft["id"], mail_draft["id"], applied_dead["id"], offer_dead["id"]})

    def test_f1_f7_backend_apply_kit_payload_feeds_autofill_in_page(self):
        with IsolatedBackendEnv() as env:
            app = env.seed_application(company="PayloadToDom GmbH", hourly_wage=22.0)
            env.create_tailored_artifacts(app["id"], "PayloadToDom", cover_text="Anschreiben aus Backend API")
            kit = env.client.get(f"/api/apply-kit/{app['id']}").json()

        html = """
        <form>
          <label for="sal">Anrede</label><select id="sal"><option value="">-</option><option value="Herr">Herr</option></select>
          <label for="fn">Vorname</label><input id="fn" type="text">
          <label for="ln">Nachname</label><input id="ln" type="text">
          <label for="li">LinkedIn</label><input id="li" type="url">
          <label for="uni">Universität</label><input id="uni" type="text">
          <label for="deg">Studiengang</label><input id="deg" type="text">
          <label for="sem">Fachsemester</label><input id="sem" type="text">
          <label for="wage">Gehaltsvorstellung</label><input id="wage" type="number">
          <label for="cov">Anschreiben</label><textarea id="cov"></textarea>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                sal: document.getElementById('sal').value,
                fn: document.getElementById('fn').value,
                ln: document.getElementById('ln').value,
                li: document.getElementById('li').value,
                uni: document.getElementById('uni').value,
                deg: document.getElementById('deg').value,
                sem: document.getElementById('sem').value,
                wage: document.getElementById('wage').value,
                cov: document.getElementById('cov').value,
            })""")
        self.assertEqual(vals["sal"], kit["profile"]["salutation"])
        self.assertEqual(vals["fn"], kit["profile"]["first_name"])
        self.assertEqual(vals["ln"], kit["profile"]["last_name"])
        self.assertEqual(vals["li"], kit["profile"]["linkedin_url"])
        self.assertEqual(vals["uni"], kit["profile"]["university"])
        self.assertEqual(vals["deg"], kit["profile"]["degree"])
        self.assertEqual(vals["sem"], kit["profile"]["semester"])
        self.assertEqual(vals["wage"], "22")
        self.assertEqual(vals["cov"], "Anschreiben aus Backend API")

    def test_f2_f6_api_applications_list_feeds_tab_auto_match(self):
        with IsolatedBackendEnv() as env:
            env.seed_application(company="Alpha GmbH", status="Beworben", job_url="https://join.com/companies/alpha/jobs/1")
            target = env.seed_application(company="Alpha GmbH", status="Entwurf", job_url="https://stepstone.de/jobs/2")
            env.seed_application(company="Zeta AG", status="Entwurf", job_url="https://zeta.example.com")
            apps = env.client.get("/api/applications").json()

        with self.chrome.new_page() as (page, errors):
            page.set_content("<html><body></body></html>")
            self.chrome.load_popup_js(page)
            self.assertEqual(errors, [])
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/alpha/jobs/99', 'Alpha GmbH - Werkstudent')",
                {"apps": apps},
            )
        self.assertIsNotNone(matched)
        matched_obj = matched.get("app", matched) if isinstance(matched, dict) else matched
        matched_id = matched_obj["id"] if isinstance(matched_obj, dict) else matched_obj
        self.assertEqual(matched_id, target["id"])

    def test_f3_f1_master_pdf_glob_urls_in_kit_are_fetchable(self):
        with IsolatedBackendEnv(create_master_pdfs=False) as env:
            (env.master_dir / "cv_candidate_2026_master.pdf").write_bytes(b"%PDF-1.4\n%CV\n")
            (env.master_dir / "anschreiben_candidate_2026_master.pdf").write_bytes(b"%PDF-1.4\n%CL\n")
            app = env.seed_application(company="MasterGlobCo")
            kit = env.client.get(f"/api/apply-kit/{app['id']}").json()
            self.assertFalse(kit["has_tailored_pdfs"])
            r_cv = env.client.get(kit["cv_url"])
            r_cl = env.client.get(kit["cover_letter_url"])
            self.assertEqual(r_cv.status_code, 200)
            self.assertEqual(r_cl.status_code, 200)
            self.assertIn(b"%CV", r_cv.content)
            self.assertIn(b"%CL", r_cl.content)

    def test_f6_f7_popup_selection_change_triggers_autofill_for_new_company(self):
        target_html = """
        <form>
          <label for="wage">Gehaltsvorstellung</label><input id="wage" type="number">
          <label for="cov">Anschreiben</label><textarea id="cov"></textarea>
        </form>
        """
        with IsolatedBackendEnv() as env:
            a1 = env.seed_application(company="First GmbH", hourly_wage=16.0, job_url="https://join.com/companies/first/jobs/1")
            a2 = env.seed_application(company="Second GmbH", hourly_wage=23.0, job_url="https://join.com/companies/second/jobs/2")
            env.create_tailored_artifacts(a1["id"], "First", cover_text="Cover First")
            env.create_tailored_artifacts(a2["id"], "Second", cover_text="Cover Second")

            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/first/jobs/1",
                tab_title="First GmbH",
                target_html=target_html,
            ) as (popup_page, target_page, _, popup_errors):
                self.assertEqual(popup_errors, [])
                self.assertEqual(popup_page.locator("#appSelect").input_value(), str(a1["id"]))
                popup_page.locator("#appSelect").select_option(str(a2["id"]))
                popup_page.wait_for_timeout(200)
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(350)

                filled_vals = target_page.evaluate("""() => ({
                    wage: document.getElementById('wage').value,
                    cov: document.getElementById('cov').value,
                })""")
        self.assertEqual(filled_vals["wage"], "23")
        self.assertEqual(filled_vals["cov"], "Cover Second")

    def test_f4_f2_api_check_links_endpoint_deletes_dead_draft_and_updates_applications_list(self):
        with IsolatedBackendEnv() as env:
            dead = env.seed_application(company="DeadLink GmbH", job_url="https://board.example.com/d", status="Entwurf")
            live = env.seed_application(company="LiveLink GmbH", job_url="https://board.example.com/l", status="Entwurf")

            def _mock_get(url, **kwargs):
                if url.endswith("/d"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/expired">Apply</a>')
                if url.endswith("/expired"):
                    return make_mock_response(url, 200, "<p>Dieses Stellenangebot wurde entfernt.</p>")
                return make_mock_response(url, 200, "<p>Active</p>")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                resp = env.client.post("/api/applications/check-links")
            self.assertEqual(resp.status_code, 200)
            apps = env.client.get("/api/applications").json()
            self.assertEqual([a["id"] for a in apps], [live["id"]])
            self.assertEqual(env.client.get(f"/api/apply-kit/{dead['id']}").status_code, 404)

    def test_f6_f2_mark_applied_from_popup_updates_backend_status_for_matched_app(self):
        with IsolatedBackendEnv() as env:
            a_other = env.seed_application(company="Other GmbH", status="Entwurf", job_url="https://other.example.com")
            a_match = env.seed_application(company="TargetMatch GmbH", status="Entwurf", job_url="https://join.com/companies/targetmatch/jobs/5")
            env.client.post(f"/api/apply-kit/select/{a_other['id']}")

            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/targetmatch/jobs/5",
                tab_title="TargetMatch GmbH",
            ) as (popup_page, _, _, popup_errors):
                self.assertEqual(popup_errors, [])
                self.assertEqual(popup_page.locator("#appSelect").input_value(), str(a_match["id"]))
                popup_page.locator("#markDoneBtn").click()
                popup_page.wait_for_timeout(250)

            self.assertEqual(env.client.get(f"/api/applications/{a_match['id']}").json()["status"], "Beworben")
            self.assertEqual(env.client.get(f"/api/applications/{a_other['id']}").json()["status"], "Entwurf")

    def test_f1_f3_tailored_output_and_transcript_urls_served_without_pii_paths(self):
        with IsolatedBackendEnv() as env:
            app = env.seed_application(company="PdfUrlCo")
            env.create_tailored_artifacts(app["id"], "PdfUrlCo")
            env.create_transcript_pdf("docs/grades_synthetic.pdf")

            kit = env.client.get(f"/api/apply-kit/{app['id']}").json()
            self.assertNotIn(str(env.root), kit["cv_url"])
            self.assertNotIn(str(env.root), kit["cover_letter_url"])
            self.assertEqual(env.client.get(kit["cv_url"]).status_code, 200)
            self.assertEqual(env.client.get(kit["cover_letter_url"]).status_code, 200)
            self.assertEqual(env.client.get(kit["transcript_url"]).status_code, 200)

    def test_f7_f1_sponsorship_inversion_and_bilingual_select_driven_by_api_profile(self):
        with IsolatedBackendEnv(profile_overrides={"work_authorization": "Ja", "us_person_itar": "Nein", "willing_to_relocate": "Nein"}) as env:
            app = env.seed_application(company="GlobalATS")
            kit = env.client.get(f"/api/apply-kit/{app['id']}").json()

        html = """
        <form>
          <fieldset><legend>Will you now or in the future require visa sponsorship?</legend>
            <label><input type="radio" name="visa" value="Yes"> Yes</label>
            <label><input type="radio" name="visa" value="No"> No</label>
          </fieldset>
          <label for="wa">Are you legally authorized to work in Germany?</label>
          <select id="wa"><option value="">-</option><option value="No">No</option><option value="Yes">Yes</option></select>
          <label for="itar">Are you a US Person under ITAR?</label>
          <select id="itar"><option value="">-</option><option value="Yes">Yes</option><option value="No">No</option></select>
          <label for="rel">Willing to relocate?</label>
          <select id="rel"><option value="">-</option><option value="Yes">Yes</option><option value="No">No</option></select>
        </form>
        """
        with self.chrome.autofill_session(html, kit, None, True, False) as (_, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                visa: document.querySelector('input[name="visa"]:checked')?.value || null,
                wa: document.getElementById('wa').value,
                itar: document.getElementById('itar').value,
                rel: document.getElementById('rel').value,
            })""")
        self.assertEqual(vals["visa"], "No")
        self.assertEqual(vals["wa"], "Yes")
        self.assertEqual(vals["itar"], "No")
        self.assertEqual(vals["rel"], "No")

    def test_f3_f8_git_tracked_files_and_e2e_tests_pass_privacy_audit_together(self):
        violations = []
        for path in git_tracked_files():
            if path.is_file():
                rel = path.relative_to(PROJECT_ROOT).as_posix()
                violations.extend(scan_text_for_privacy_violations(path.read_text(encoding="utf-8", errors="replace"), rel))
        for path in sorted((PROJECT_ROOT / "tests" / "e2e").glob("*.py")):
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            violations.extend(scan_text_for_privacy_violations(path.read_text(encoding="utf-8"), rel, allow_example_phone=True))
        self.assertEqual(violations, [], f"Combined privacy audit failed: {violations}")


if __name__ == "__main__":
    unittest.main()
