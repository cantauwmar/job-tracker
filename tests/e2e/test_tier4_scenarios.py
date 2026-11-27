import json
import re
import unittest
from unittest.mock import patch

from tests.e2e.helpers import (
    ALL_R3_PROFILE_KEYS,
    MINIMAL_PDF_B64,
    PROJECT_ROOT,
    IsolatedBackendEnv,
    PlaywrightChromeRunner,
    git_tracked_files,
    load_synthetic_profile,
    make_mock_response,
    scan_text_for_privacy_violations,
)


class TestTier4RealWorldScenarios(unittest.TestCase):
    """Tier 4: Full end-to-end real-world workflow scenarios."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = PlaywrightChromeRunner().start()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.stop()

    def test_scenario_1_join_com_email_opened_german_working_student_flow(self):
        join_form_html = """
        <!DOCTYPE html>
        <html lang="de"><body>
          <h1>Bewerbung: Werkstudent Softwareentwicklung — Acme Robotics GmbH</h1>
          <form id="join-form">
            <div class="row">
              <span id="lbl-sal">Anrede</span>
              <div class="w1"><div class="w2"><select aria-labelledby="lbl-sal" id="j-sal"><option value="">Bitte wählen</option><option value="Frau">Frau</option><option value="Herr">Herr</option></select></div></div>
            </div>
            <div class="row">
              <span id="lbl-fn">Vorname</span>
              <div class="w1"><div class="w2"><input aria-labelledby="lbl-fn" id="j-fn" type="text"></div></div>
            </div>
            <div class="row">
              <span id="lbl-ln">Nachname</span>
              <div class="w1"><div class="w2"><input aria-labelledby="lbl-ln" id="j-ln" type="text"></div></div>
            </div>
            <div class="row">
              <span id="lbl-em">E-Mail-Adresse</span>
              <div class="w1"><div class="w2"><input aria-labelledby="lbl-em" id="j-em" type="email"></div></div>
            </div>
            <div class="row">
              <span id="lbl-ph">Telefonnummer</span>
              <div class="w1"><div class="w2"><input aria-labelledby="lbl-ph" id="j-ph" type="tel"></div></div>
            </div>
            <div class="row">
              <span id="lbl-st">Straße und Hausnummer</span>
              <div class="w1"><input aria-labelledby="lbl-st" id="j-st" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-zp">Postleitzahl</span>
              <div class="w1"><input aria-labelledby="lbl-zp" id="j-zp" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-ct">Wohnort</span>
              <div class="w1"><input aria-labelledby="lbl-ct" id="j-ct" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-li">LinkedIn-Profil</span>
              <div class="w1"><input aria-labelledby="lbl-li" id="j-li" type="url"></div>
            </div>
            <div class="row">
              <span id="lbl-gh">GitHub</span>
              <div class="w1"><input aria-labelledby="lbl-gh" id="j-gh" type="url"></div>
            </div>
            <div class="row">
              <span id="lbl-pf">Persönliche Website / Portfolio</span>
              <div class="w1"><input aria-labelledby="lbl-pf" id="j-pf" type="url"></div>
            </div>
            <div class="row">
              <span id="lbl-uni">Hochschule / Universität</span>
              <div class="w1"><input aria-labelledby="lbl-uni" id="j-uni" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-deg">Studiengang / Abschluss</span>
              <div class="w1"><input aria-labelledby="lbl-deg" id="j-deg" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-sem">Aktuelles Fachsemester</span>
              <div class="w1"><input aria-labelledby="lbl-sem" id="j-sem" type="text"></div>
            </div>
            <div class="row">
              <span id="lbl-wage">Gehaltsvorstellung (pro Stunde)</span>
              <div class="w1"><input aria-labelledby="lbl-wage" id="j-wage" type="number"></div>
            </div>
            <fieldset><legend>Arbeitserlaubnis in Deutschland vorhanden?</legend>
              <label><input type="radio" name="work_auth" value="Ja"> Ja</label>
              <label><input type="radio" name="work_auth" value="Nein"> Nein</label>
            </fieldset>
            <fieldset><legend>Umzugsbereitschaft</legend>
              <label><input type="radio" name="relocate" value="Ja"> Ja</label>
              <label><input type="radio" name="relocate" value="Nein"> Nein</label>
            </fieldset>
            <div class="row">
              <label for="j-cov">Motivationsschreiben / Über mich</label>
              <textarea id="j-cov"></textarea>
            </div>
            <div class="row">
              <label for="j-cv">Lebenslauf (CV)</label>
              <input id="j-cv" type="file">
            </div>
            <div class="row">
              <label for="j-other">Sonstige Dokumente (Other)</label>
              <input id="j-other" type="file" multiple>
            </div>
          </form>
        </body></html>
        """
        with IsolatedBackendEnv() as env:
            stale_app = env.seed_application(company="Stale Old GmbH", status="Entwurf", job_url="https://old.example.com", hourly_wage=14.0)
            env.seed_application(company="Acme Robotics GmbH", position="Older Applied", status="Beworben", job_url="https://join.com/companies/acme-robotics/jobs/1")
            target = env.seed_application(
                company="Acme Robotics GmbH",
                position="Werkstudent Softwareentwicklung",
                status="Entwurf",
                job_url="https://stepstone.de/stellenangebote--acme-robotics--99.html",
                hourly_wage=19.5,
            )
            env.create_tailored_artifacts(target["id"], "Acme_Robotics", cover_text="Sehr geehrte Damen und Herren bei Acme Robotics!")
            env.create_transcript_pdf("docs/transcript.pdf")
            # Lock .active_apply.json to stale_app (simulating user NOT clicking dashboard "Im Browser bewerben")
            env.client.post(f"/api/apply-kit/select/{stale_app['id']}")

            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/acme-robotics/jobs/482910-werkstudent",
                tab_title="Bewerbung: Werkstudent Softwareentwicklung bei Acme Robotics",
                target_html=join_form_html,
            ) as (popup_page, target_page, _, popup_errors):
                self.assertEqual(popup_errors, [])
                self.assertEqual(popup_page.locator("#appSelect").input_value(), str(target["id"]))
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(450)

                dom = target_page.evaluate("""() => ({
                    sal: document.getElementById('j-sal').value,
                    fn: document.getElementById('j-fn').value,
                    ln: document.getElementById('j-ln').value,
                    em: document.getElementById('j-em').value,
                    ph: document.getElementById('j-ph').value,
                    st: document.getElementById('j-st').value,
                    zp: document.getElementById('j-zp').value,
                    ct: document.getElementById('j-ct').value,
                    li: document.getElementById('j-li').value,
                    gh: document.getElementById('j-gh').value,
                    pf: document.getElementById('j-pf').value,
                    uni: document.getElementById('j-uni').value,
                    deg: document.getElementById('j-deg').value,
                    sem: document.getElementById('j-sem').value,
                    wage: document.getElementById('j-wage').value,
                    work_auth: document.querySelector('input[name="work_auth"]:checked')?.value || null,
                    relocate: document.querySelector('input[name="relocate"]:checked')?.value || null,
                    cov: document.getElementById('j-cov').value,
                    cv_files: document.getElementById('j-cv').files.length,
                    other_files: document.getElementById('j-other').files.length,
                })""")

                popup_page.locator("#markDoneBtn").click()
                popup_page.wait_for_timeout(250)

            p = env.profile
            self.assertEqual(dom["sal"], p["salutation"])
            self.assertEqual(dom["fn"], p["first_name"])
            self.assertEqual(dom["ln"], p["last_name"])
            self.assertEqual(dom["em"], p["apply_email"])
            self.assertEqual(dom["ph"], p["phone"])
            self.assertEqual(dom["st"], p["street"])
            self.assertEqual(dom["zp"], p["zip"])
            self.assertEqual(dom["ct"], p["city"])
            self.assertEqual(dom["li"], p["linkedin_url"])
            self.assertEqual(dom["gh"], p["github_url"])
            self.assertEqual(dom["pf"], p["portfolio_url"])
            self.assertEqual(dom["uni"], p["university"])
            self.assertEqual(dom["deg"], p["degree"])
            self.assertEqual(dom["sem"], p["semester"])
            self.assertEqual(dom["wage"], "19.50")
            self.assertEqual(dom["work_auth"], "Ja")
            self.assertEqual(dom["relocate"], "Nein")
            self.assertEqual(dom["cov"], "Sehr geehrte Damen und Herren bei Acme Robotics!")
            self.assertEqual(dom["cv_files"], 1)
            self.assertGreaterEqual(dom["other_files"], 1)
            self.assertEqual(env.client.get(f"/api/applications/{target['id']}").json()["status"], "Beworben")

    def test_scenario_2_greenhouse_english_internship_visa_sponsorship_and_combobox(self):
        with IsolatedBackendEnv(profile_overrides={"place_of_birth": "Potsdam"}) as env:
            app = env.seed_application(company="Greenhouse Labs", position="ML Intern", hourly_wage=21.0)
            env.create_tailored_artifacts(app["id"], "Greenhouse_Labs", cover_text="Dear Greenhouse Team, I am excited to apply.")
            env.create_transcript_pdf("docs/transcript.pdf")
            kit = env.client.get(f"/api/apply-kit/{app['id']}").json()

        greenhouse_html = """
        <!DOCTYPE html>
        <html lang="en"><body>
          <form>
            <label for="gh-fn">First Name</label><input id="gh-fn" type="text">
            <label for="gh-ln">Last Name</label><input id="gh-ln" type="text">
            <label for="gh-em">Email</label><input id="gh-em" type="email">
            <label for="gh-ph">Phone</label><input id="gh-ph" type="tel">
            <label for="gh-pob">Place of Birth</label><input id="gh-pob" type="text">
            <label for="gh-city">City</label><input id="gh-city" type="text">
            <label for="gh-grad">Expected Graduation</label><input id="gh-grad" type="text">
            <label for="gh-hrs">Weekly Hours</label><input id="gh-hrs" type="number">
            <label for="gh-li">LinkedIn Profile</label><input id="gh-li" type="url">
            <label for="gh-gh">GitHub</label><input id="gh-gh" type="url">
            <label for="gh-pf">Personal Website</label><input id="gh-pf" type="url">
            <label id="lbl-cnt">Country</label>
            <div id="cb-cnt" role="combobox" aria-labelledby="lbl-cnt" tabindex="0">Select...</div>
            <label id="lbl-uni">University</label>
            <input id="cb-uni" role="combobox" aria-labelledby="lbl-uni">
            <label id="lbl-deg">Degree</label>
            <div id="cb-deg" role="combobox" aria-labelledby="lbl-deg" tabindex="0">Select...</div>
            <fieldset><legend>Are you authorized to work in Germany?</legend>
              <label><input type="radio" name="auth" value="Yes"> Yes</label>
              <label><input type="radio" name="auth" value="No"> No</label>
            </fieldset>
            <fieldset><legend>Do you require visa sponsorship now or in the future?</legend>
              <label><input type="radio" name="spons" value="Yes"> Yes</label>
              <label><input type="radio" name="spons" value="No"> No</label>
            </fieldset>
            <fieldset><legend>Are you a US Person (ITAR)?</legend>
              <label><input type="radio" name="itar" value="Yes"> Yes</label>
              <label><input type="radio" name="itar" value="No"> No</label>
            </fieldset>
            <label for="gh-cov">Cover Letter</label><textarea id="gh-cov"></textarea>
            <label for="gh-cv">Resume / CV</label><input id="gh-cv" type="file">
            <label for="gh-cl">Cover Letter PDF</label><input id="gh-cl" type="file">
            <label for="gh-tr">Transcript</label><input id="gh-tr" type="file">
          </form>
          <div id="gh-portal"></div>
          <script>
            function bindCombo(id, opts) {
              const el = document.getElementById(id);
              el.addEventListener('click', () => {
                setTimeout(() => {
                  const portal = document.getElementById('gh-portal');
                  portal.innerHTML = '';
                  const lb = document.createElement('div');
                  lb.setAttribute('role', 'listbox');
                  opts.forEach(o => {
                    const item = document.createElement('div');
                    item.setAttribute('role', 'option');
                    item.textContent = o;
                    item.addEventListener('click', () => {
                      if (el.tagName === 'INPUT') el.value = o;
                      else el.textContent = o;
                      el.setAttribute('data-val', o);
                      portal.innerHTML = '';
                    });
                    lb.appendChild(item);
                  });
                  portal.appendChild(lb);
                }, 15);
              });
            }
            bindCombo('cb-cnt', ['United States', 'Germany', 'United Kingdom']);
            bindCombo('cb-uni', ['RWTH Aachen', 'Technische Universität Berlin']);
            bindCombo('cb-deg', ['B.Sc. Informatik', 'M.Sc. Computer Science']);
          </script>
        </body></html>
        """
        pdfs = {"cv": MINIMAL_PDF_B64, "cover": MINIMAL_PDF_B64, "transcript": MINIMAL_PDF_B64}
        with self.chrome.autofill_session(greenhouse_html, kit, pdfs, True, True, serialized_only=True) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                fn: document.getElementById('gh-fn').value,
                ln: document.getElementById('gh-ln').value,
                em: document.getElementById('gh-em').value,
                ph: document.getElementById('gh-ph').value,
                pob: document.getElementById('gh-pob').value,
                city: document.getElementById('gh-city').value,
                grad: document.getElementById('gh-grad').value,
                hrs: document.getElementById('gh-hrs').value,
                li: document.getElementById('gh-li').value,
                gh: document.getElementById('gh-gh').value,
                pf: document.getElementById('gh-pf').value,
                cnt: document.getElementById('cb-cnt').getAttribute('data-val'),
                uni: document.getElementById('cb-uni').getAttribute('data-val'),
                deg: document.getElementById('cb-deg').getAttribute('data-val'),
                auth: document.querySelector('input[name="auth"]:checked')?.value || null,
                spons: document.querySelector('input[name="spons"]:checked')?.value || null,
                itar: document.querySelector('input[name="itar"]:checked')?.value || null,
                cov: document.getElementById('gh-cov').value,
                cv: document.getElementById('gh-cv').files.length,
                cl: document.getElementById('gh-cl').files.length,
                tr: document.getElementById('gh-tr').files.length,
            })""")
        p = kit["profile"]
        self.assertEqual(vals["fn"], p["first_name"])
        self.assertEqual(vals["ln"], p["last_name"])
        self.assertEqual(vals["em"], p["apply_email"])
        self.assertEqual(vals["ph"], p["phone"])
        self.assertEqual(vals["pob"], "Potsdam")
        self.assertEqual(vals["city"], p["city"])
        self.assertEqual(vals["grad"], p["expected_graduation"])
        self.assertEqual(vals["hrs"], p["weekly_hours_num"])
        self.assertEqual(vals["li"], p["linkedin_url"])
        self.assertEqual(vals["gh"], p["github_url"])
        self.assertEqual(vals["pf"], p["portfolio_url"])
        self.assertEqual(vals["cnt"], "Germany")
        self.assertEqual(vals["uni"], p["university"])
        self.assertEqual(vals["deg"], p["degree"])
        self.assertEqual(vals["auth"], "Yes")
        self.assertEqual(vals["spons"], "No")
        self.assertEqual(vals["itar"], "No")
        self.assertEqual(vals["cov"], "Dear Greenhouse Team, I am excited to apply.")
        self.assertEqual(vals["cv"], 1)
        self.assertEqual(vals["cl"], 1)
        self.assertEqual(vals["tr"], 1)
        self.assertEqual(res["filesAttached"], 3)

    def test_scenario_3_personio_mittelstand_german_form_with_umlauts_and_stale_recovery(self):
        with IsolatedBackendEnv() as env:
            app = env.seed_application(
                company="Müller & Söhne Engineering GmbH",
                position="Werkstudent Datenanalyse",
                hourly_wage=None,
                notes="Vergütung: 17 - 20 €/h, remote möglich",
            )
            env.create_tailored_artifacts(app["id"], "Mueller", cover_text="Anschreiben für Müller & Söhne")
            # Simulate stale .active_apply.json pointing to deleted draft
            env.active_apply_file.write_text(json.dumps({"app_id": 424242}), encoding="utf-8")

            active_resp = env.client.get("/api/apply-kit/active")
            self.assertEqual(active_resp.status_code, 200)
            kit = active_resp.json()
            self.assertEqual(kit["app_id"], app["id"])
            self.assertEqual(kit["expected_wage_num"], "19.50")

        personio_html = """
        <!DOCTYPE html><html lang="de"><body>
          <form>
            <label for="p-fn">Vorname</label><input id="p-fn" type="text">
            <label for="p-ln">Nachname</label><input id="p-ln" type="text">
            <label for="p-em">E-Mail</label><input id="p-em" type="email">
            <label for="p-ph">Handynummer</label><input id="p-ph" type="tel">
            <label for="p-st">Straße</label><input id="p-st" type="text">
            <label for="p-zp">PLZ</label><input id="p-zp" type="text">
            <label for="p-ct">Wohnort</label><input id="p-ct" type="text">
            <label for="p-pob">Geburtsort</label><input id="p-pob" type="text">
            <label for="p-cit">Staatsangehörigkeit</label><input id="p-cit" type="text">
            <label for="p-start">Frühestmöglicher Eintrittstermin</label><input id="p-start" type="date">
            <label for="p-hrs">Wöchentliche Arbeitszeit (Stunden)</label><input id="p-hrs" type="number">
            <label for="p-wage">Gehaltsvorstellung</label><input id="p-wage" type="text">
            <label for="p-about">Über mich</label><textarea id="p-about"></textarea>
            <label><input id="p-gdpr" type="checkbox"> Datenschutzhinweise akzeptieren</label>
            <label for="p-bundle">Bewerbungsunterlagen (Dokumente hochladen)</label><input id="p-bundle" type="file" multiple>
          </form>
        </body></html>
        """
        pdfs = {"cv": MINIMAL_PDF_B64, "cover": MINIMAL_PDF_B64, "transcript": None}
        with self.chrome.autofill_session(personio_html, kit, pdfs, True, True) as (res, page, errors):
            self.assertEqual(errors, [])
            vals = page.evaluate("""() => ({
                fn: document.getElementById('p-fn').value,
                ln: document.getElementById('p-ln').value,
                em: document.getElementById('p-em').value,
                ph: document.getElementById('p-ph').value,
                st: document.getElementById('p-st').value,
                zp: document.getElementById('p-zp').value,
                ct: document.getElementById('p-ct').value,
                pob: document.getElementById('p-pob').value,
                cit: document.getElementById('p-cit').value,
                start: document.getElementById('p-start').value,
                hrs: document.getElementById('p-hrs').value,
                wage: document.getElementById('p-wage').value,
                about: document.getElementById('p-about').value,
                gdpr: document.getElementById('p-gdpr').checked,
                bundle_files: document.getElementById('p-bundle').files.length,
            })""")
        p = kit["profile"]
        self.assertEqual(vals["fn"], p["first_name"])
        self.assertEqual(vals["ln"], p["last_name"])
        self.assertEqual(vals["em"], p["apply_email"])
        self.assertEqual(vals["ph"], p["phone"])
        self.assertEqual(vals["st"], p["street"])
        self.assertEqual(vals["zp"], p["zip"])
        self.assertEqual(vals["ct"], p["city"])
        self.assertEqual(vals["pob"], p["place_of_birth"])
        self.assertEqual(vals["cit"], p["citizenship"])
        self.assertRegex(vals["start"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(vals["hrs"], p["weekly_hours_num"])
        self.assertEqual(vals["wage"], "19.50 €/h")
        self.assertEqual(vals["about"], "Anschreiben für Müller & Söhne")
        self.assertFalse(vals["gdpr"])
        self.assertEqual(vals["bundle_files"], 2)

    def test_scenario_4_mixed_job_board_2hop_cleanup_then_extension_autofill(self):
        with IsolatedBackendEnv() as env:
            d_stepstone = env.seed_application(company="DeadStepStone", job_url="https://board.example.com/ss-dead", status="Entwurf")
            d_stellenwerk = env.seed_application(company="DeadStellenwerk", job_url="https://board.example.com/sw-dead", status="Entwurf")
            a_mailto = env.seed_application(company="Mailto GmbH", job_url="https://board.example.com/mailto", status="Entwurf")
            a_xing = env.seed_application(company="XingAuth AG", job_url="https://board.example.com/xing", status="Entwurf")
            a_cf = env.seed_application(company="CloudflareCo", job_url="https://board.example.com/cf403", status="Entwurf")
            a_join = env.seed_application(company="Surviving JoinTech", job_url="https://join.com/companies/jointech/jobs/88", status="Entwurf", hourly_wage=20.0)
            a_applied = env.seed_application(company="AlreadyAppliedCo", job_url="https://board.example.com/applied-dead", status="Beworben")

            # Point .active_apply.json at d_stepstone (about to be deleted!)
            env.client.post(f"/api/apply-kit/select/{d_stepstone['id']}")

            def _mock_get(url, **kwargs):
                if url.endswith("/ss-dead"):
                    return make_mock_response(url, 200, '<a href="https://boards.greenhouse.io/dead/jobs/1">Jetzt bewerben</a>')
                if url.endswith("/sw-dead"):
                    return make_mock_response(url, 200, '<a href="https://personio.example.com/closed">Bewerben</a>')
                if url.endswith("/mailto"):
                    return make_mock_response(url, 200, '<a href="mailto:hr@example.com">Apply</a>')
                if url.endswith("/xing"):
                    return make_mock_response(url, 200, '<a href="https://login.xing.com/oauth">Jetzt bewerben</a>')
                if url.endswith("/cf403"):
                    return make_mock_response(url, 200, '<a href="https://ats.example.com/blocked">Apply Now</a>')
                if "jointech" in url:
                    return make_mock_response(url, 200, '<form><input name="email"></form>')
                if "greenhouse.io/dead" in url:
                    return make_mock_response(url, 404, "Not Found")
                if "personio.example.com/closed" in url:
                    return make_mock_response(url, 200, "<p>Dieses Stellenangebot ist leider nicht mehr verfügbar.</p>")
                if url.endswith("/blocked"):
                    return make_mock_response(url, 403, "Forbidden")
                return make_mock_response(url, 404, "Not Found")

            with patch("harness.check_links.requests.get", side_effect=_mock_get):
                report = env.client.post("/api/applications/check-links").json()

            self.assertEqual(report["removed_count"], 2)
            self.assertEqual({r["id"] for r in report["removed"]}, {d_stepstone["id"], d_stellenwerk["id"]})
            remaining = {r["id"] for r in env.client.get("/api/applications").json()}
            self.assertEqual(remaining, {a_mailto["id"], a_xing["id"], a_cf["id"], a_join["id"], a_applied["id"]})

            # Active kit fallback must not 404 after d_stepstone deletion
            self.assertEqual(env.client.get("/api/apply-kit/active").status_code, 200)

            # Extension popup opens on Surviving JoinTech tab and autofills cleanly
            target_html = '<form><label for="fn">First Name</label><input id="fn" type="text"><label for="w">Salary</label><input id="w" type="number"></form>'
            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/jointech/jobs/88",
                tab_title="Surviving JoinTech — Working Student",
                target_html=target_html,
            ) as (popup_page, target_page, _, popup_errors):
                self.assertEqual(popup_errors, [])
                self.assertEqual(popup_page.locator("#appSelect").input_value(), str(a_join["id"]))
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(300)
                filled_fn = target_page.locator("#fn").input_value()
                filled_w = target_page.locator("#w").input_value()

        self.assertEqual(filled_fn, env.profile["first_name"])
        self.assertEqual(filled_w, "20")

    def test_scenario_5_full_repository_privacy_and_hygiene_audit(self):
        violations = []
        for path in git_tracked_files():
            if not path.is_file():
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            violations.extend(scan_text_for_privacy_violations(text, rel))

        for extra_rel in (
            "chrome_extension/manifest.json",
            "chrome_extension/popup.html",
            "chrome_extension/popup.js",
            "harness/check_links.py",
            "harness/apply_copilot.py",
            "harness/profile.example.json",
        ):
            p = PROJECT_ROOT / extra_rel
            if p.exists():
                allow_phone = extra_rel == "harness/profile.example.json"
                violations.extend(scan_text_for_privacy_violations(p.read_text(encoding="utf-8"), extra_rel, allow_example_phone=allow_phone))

        for test_file in sorted((PROJECT_ROOT / "tests" / "e2e").glob("*.py")):
            rel = test_file.relative_to(PROJECT_ROOT).as_posix()
            violations.extend(scan_text_for_privacy_violations(test_file.read_text(encoding="utf-8"), rel, allow_example_phone=True))

        self.assertEqual(violations, [], f"Repo privacy audit failed: {violations}")
        prof_example = load_synthetic_profile()
        for k in ALL_R3_PROFILE_KEYS:
            self.assertIn(k, prof_example)

    def test_scenario_6_async_tailoring_polling_then_delayed_pdf_attachment(self):
        import main as main_mod
        target_html = """
        <form>
          <label for="fn">Vorname</label><input id="fn" type="text">
          <label for="cv">Lebenslauf</label><input id="cv" type="file">
        </form>
        """
        with IsolatedBackendEnv() as env:
            app = env.seed_application(company="AsyncTailor GmbH", job_url="https://join.com/companies/asynctailor/jobs/1")
            main_mod.TAILORING_IN_PROGRESS.add(app["id"])

            with self.chrome.popup_ui_session(
                env.client,
                tab_url="https://join.com/companies/asynctailor/jobs/1",
                tab_title="AsyncTailor GmbH",
                target_html=target_html,
            ) as (popup_page, target_page, _, popup_errors):
                self.assertEqual(popup_errors, [])
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_timeout(300)
                # Text should already be filled while tailoring is still running
                self.assertEqual(target_page.locator("#fn").input_value(), env.profile["first_name"])
                self.assertEqual(target_page.locator("#cv").evaluate("el => el.files.length"), 0)

                # Tailoring finishes -> polling loop should attach PDFs automatically
                env.create_tailored_artifacts(app["id"], "AsyncTailor")
                main_mod.TAILORING_IN_PROGRESS.discard(app["id"])
                popup_page.wait_for_timeout(2000)

                cv_count = target_page.locator("#cv").evaluate("el => el.files.length")
                status_text = popup_page.locator("#statusMsg").inner_text()

        self.assertEqual(cv_count, 1)
        self.assertIn("PDF", status_text)


if __name__ == "__main__":
    unittest.main()
