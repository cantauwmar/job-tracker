import base64
import json
import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
POPUP_JS_PATH = REPO_ROOT / "chrome_extension" / "popup.js"
POPUP_HTML_PATH = REPO_ROOT / "chrome_extension" / "popup.html"
PROFILE_EXAMPLE_PATH = REPO_ROOT / "harness" / "profile.example.json"


def load_example_profile() -> dict:
    with open(PROFILE_EXAMPLE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def build_mock_kit(profile: dict) -> dict:
    return {
        "status": "ok",
        "app_id": 42,
        "company": "Acme Robotics GmbH",
        "position": "Werkstudent Backend",
        "job_url": "https://join.com/companies/acme-robotics/jobs/12345",
        "tailoring_in_progress": False,
        "has_tailored_pdfs": True,
        "cover_letter_text": "Sehr geehrte Damen und Herren, ich bewerbe mich als Werkstudent.",
        "cv_url": "/output/42_Acme/CV.pdf",
        "cover_letter_url": "/output/42_Acme/Anschreiben.pdf",
        "transcript_url": "/api/apply-kit/transcript",
        "cv_filename": "CV_Max_Mustermann.pdf",
        "cover_filename": "Anschreiben_Max_Mustermann.pdf",
        "transcript_filename": "Studienzeugnis.pdf",
        "expected_wage_text": "18 €/h",
        "expected_wage_num": "18",
        "profile": {
            "name": profile.get("name", ""),
            "first_name": profile.get("first_name", ""),
            "last_name": profile.get("last_name", ""),
            "apply_email": profile.get("apply_email", ""),
            "email": profile.get("email", ""),
            "phone": profile.get("phone", ""),
            "street": profile.get("street", ""),
            "zip": profile.get("zip", ""),
            "city": profile.get("city", ""),
            "portfolio_url": profile.get("portfolio_url", ""),
            "github_url": profile.get("github_url", ""),
            "availability": profile.get("availability", ""),
            "salutation": profile.get("salutation", ""),
            "gender": profile.get("gender", ""),
            "country": profile.get("country", ""),
            "citizenship": profile.get("citizenship", ""),
            "place_of_birth": profile.get("place_of_birth", ""),
            "work_authorization": profile.get("work_authorization", ""),
            "us_person_itar": profile.get("us_person_itar", ""),
            "willing_to_relocate": profile.get("willing_to_relocate", ""),
            "linkedin_url": profile.get("linkedin_url", ""),
            "expected_graduation": profile.get("expected_graduation", ""),
            "weekly_hours_num": profile.get("weekly_hours_num", ""),
            "university": profile.get("university", ""),
            "degree": profile.get("degree", ""),
            "semester": profile.get("semester", ""),
        },
    }


def build_mock_pdfs() -> dict:
    sample = base64.b64encode(b"%PDF-1.4\n%mock\n").decode("ascii")
    return {"cv": sample, "cover": sample, "transcript": sample}


FULL_MOCK_FORM_HTML = """<!DOCTYPE html>
<html lang="de">
<head><meta charset="UTF-8"><title>Bewerbung</title></head>
<body>
  <form id="app-form">
    <!-- Multi-wrapper React/join.com style inputs -->
    <div class="field-group">
      <div class="label-wrap"><span>Vorname *</span></div>
      <div class="input-outer"><div class="input-inner"><input type="text" id="f-first" name="first_name"></div></div>
    </div>
    <div class="field-group">
      <div class="label-wrap"><span>Nachname *</span></div>
      <div class="input-outer"><div class="input-inner"><input type="text" id="f-last" name="last_name"></div></div>
    </div>
    <div class="field-group">
      <label for="f-fullname">Vollständiger Name</label>
      <input type="text" id="f-fullname">
    </div>
    <div class="field-group">
      <label for="f-email">E-Mail-Adresse</label>
      <input type="email" id="f-email">
    </div>
    <div class="field-group">
      <label for="f-phone">Telefonnummer</label>
      <input type="tel" id="f-phone">
    </div>
    <div class="field-group">
      <label for="f-street">Straße &amp; Hausnummer</label>
      <input type="text" id="f-street">
    </div>
    <div class="field-group">
      <label for="f-zip">Postleitzahl</label>
      <input type="text" id="f-zip">
    </div>
    <div class="field-group">
      <label for="f-city">Wohnort / City</label>
      <input type="text" id="f-city">
    </div>
    <div class="field-group">
      <label for="f-birthplace">Geburtsort / Place of Birth</label>
      <input type="text" id="f-birthplace">
    </div>
    <div class="field-group">
      <label for="f-linkedin">LinkedIn Profil URL</label>
      <input type="url" id="f-linkedin">
    </div>
    <div class="field-group">
      <label for="f-github">GitHub Profil</label>
      <input type="url" id="f-github">
    </div>
    <div class="field-group">
      <label for="f-portfolio">Persönliche Webseite / Portfolio</label>
      <input type="url" id="f-portfolio">
    </div>
    <div class="field-group">
      <label for="f-uni">Universität / Hochschule</label>
      <input type="text" id="f-uni">
    </div>
    <div class="field-group">
      <label for="f-semester">Aktuelles Fachsemester</label>
      <input type="text" id="f-semester">
    </div>
    <div class="field-group">
      <label for="f-hours">Gewünschte Wochenstunden</label>
      <input type="number" id="f-hours">
    </div>
    <div class="field-group">
      <label for="f-wage">Gehaltsvorstellung (€/h)</label>
      <input type="number" id="f-wage">
    </div>
    <div class="field-group">
      <label for="f-grad">Voraussichtliches Abschlussdatum</label>
      <input type="month" id="f-grad">
    </div>
    <div class="field-group">
      <label for="f-avail">Verfügbarkeit / Startdatum</label>
      <input type="text" id="f-avail">
    </div>

    <!-- Umlaut boundary test in textarea -->
    <div class="field-group">
      <label for="f-cover">Über mich / Anschreiben</label>
      <textarea id="f-cover"></textarea>
    </div>

    <!-- Select elements with DE/EN synonyms -->
    <div class="field-group">
      <label for="s-salutation">Anrede</label>
      <select id="s-salutation">
        <option value="">Bitte wählen</option>
        <option value="ms">Ms.</option>
        <option value="mr">Mr.</option>
        <option value="div">Divers</option>
      </select>
    </div>
    <div class="field-group">
      <label for="s-gender">Geschlecht / Gender</label>
      <select id="s-gender">
        <option value="">Please select</option>
        <option value="female">Female</option>
        <option value="male">Male</option>
        <option value="diverse">Diverse</option>
      </select>
    </div>
    <div class="field-group">
      <label for="s-country">Land / Country</label>
      <select id="s-country">
        <option value="">Select</option>
        <option value="AT">Österreich</option>
        <option value="DE">Deutschland</option>
      </select>
    </div>
    <div class="field-group">
      <label for="s-citizen">Staatsangehörigkeit</label>
      <select id="s-citizen">
        <option value="">Auswählen</option>
        <option value="fr">French</option>
        <option value="de">German</option>
      </select>
    </div>
    <div class="field-group">
      <label for="s-degree">Studienabschluss</label>
      <select id="s-degree">
        <option value="">Auswählen</option>
        <option value="master">Master of Science</option>
        <option value="bachelor">Bachelor</option>
      </select>
    </div>

    <!-- Radio groups including sponsorship inversion -->
    <fieldset id="fs-workauth">
      <legend>Haben Sie eine gültige Arbeitserlaubnis?</legend>
      <label><input type="radio" name="work_auth" value="yes"> Yes</label>
      <label><input type="radio" name="work_auth" value="no"> No</label>
    </fieldset>

    <div class="field-group">
      <span id="visa-q-label">Will you now or in the future require visa sponsorship?</span>
      <div role="radiogroup" aria-labelledby="visa-q-label">
        <label><input type="radio" name="visa_sponsor" value="yes"> Yes</label>
        <label><input type="radio" name="visa_sponsor" value="no"> No</label>
      </div>
    </div>

    <fieldset id="fs-itar">
      <legend>Are you a US Person (ITAR)?</legend>
      <label><input type="radio" name="itar" value="yes"> Yes</label>
      <label><input type="radio" name="itar" value="no"> No</label>
    </fieldset>

    <fieldset id="fs-relocate">
      <legend>Willing to relocate / Umzugsbereitschaft?</legend>
      <label><input type="radio" name="reloc" value="ja"> Ja</label>
      <label><input type="radio" name="reloc" value="nein"> Nein</label>
    </fieldset>

    <!-- GDPR checkbox must NOT be auto-checked -->
    <div class="field-group">
      <label><input type="checkbox" id="gdpr-consent"> Ich stimme der Datenschutzerklärung zu</label>
    </div>

    <!-- Async ARIA combobox (join.com / React portal pattern) -->
    <div class="field-group">
      <span id="cb-country-lbl">Herkunftsland / Country</span>
      <button type="button" id="cb-country" role="combobox" aria-haspopup="listbox"
              aria-labelledby="cb-country-lbl" aria-controls="cb-country-list"
              aria-expanded="false">Bitte wählen</button>
      <div id="cb-portal"></div>
    </div>

    <!-- File upload slots: join.com style (CV + Other without dedicated cover) -->
    <div class="upload-box">
      <div class="upload-title">Lebenslauf / CV *</div>
      <div class="dropzone"><input type="file" id="file-cv"></div>
    </div>
    <div class="upload-box">
      <div class="upload-title">Weitere Dokumente / Additional Documents</div>
      <div class="dropzone"><input type="file" id="file-other" multiple></div>
    </div>
  </form>

  <script>
    const cb = document.getElementById("cb-country");
    const portal = document.getElementById("cb-portal");
    cb.addEventListener("click", () => {
      setTimeout(() => {
        if (document.getElementById("cb-country-list")) return;
        const ul = document.createElement("ul");
        ul.id = "cb-country-list";
        ul.setAttribute("role", "listbox");
        const opt1 = document.createElement("li");
        opt1.setAttribute("role", "option");
        opt1.setAttribute("data-value", "US");
        opt1.textContent = "United States";
        const opt2 = document.createElement("li");
        opt2.setAttribute("role", "option");
        opt2.setAttribute("data-value", "DE");
        opt2.textContent = "Deutschland";
        opt2.addEventListener("click", () => {
          cb.textContent = "Deutschland";
          cb.setAttribute("data-selected", "DE");
          ul.remove();
        });
        ul.appendChild(opt1);
        ul.appendChild(opt2);
        portal.appendChild(ul);
      }, 15);
    });
  </script>
</body>
</html>
"""


class ExtensionDomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            headless=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def test_autofill_full_greenhouse_and_join_form(self):
        profile = load_example_profile()
        # Use distinct place_of_birth in one check to verify place_of_birth vs city ordering
        profile["place_of_birth"] = "Potsdam"
        kit = build_mock_kit(profile)
        pdfs = build_mock_pdfs()

        page = self.browser.new_page()
        try:
            page.set_content(FULL_MOCK_FORM_HTML)
            page.add_script_tag(path=str(POPUP_JS_PATH))

            res = page.evaluate(
                "async ({kit, pdfs}) => await autofillInPage(kit, pdfs, true, true)",
                {"kit": kit, "pdfs": pdfs},
            )

            self.assertGreaterEqual(res["filled"], 27)
            self.assertEqual(res["filesAttached"], 3)

            # Text / URL / Month / Number / Textarea assertions
            self.assertEqual(page.locator("#f-first").input_value(), profile["first_name"])
            self.assertEqual(page.locator("#f-last").input_value(), profile["last_name"])
            self.assertEqual(page.locator("#f-fullname").input_value(), profile["name"])
            self.assertEqual(page.locator("#f-email").input_value(), profile["apply_email"])
            self.assertEqual(page.locator("#f-phone").input_value(), profile["phone"])
            self.assertEqual(page.locator("#f-street").input_value(), profile["street"])
            self.assertEqual(page.locator("#f-zip").input_value(), profile["zip"])
            self.assertEqual(page.locator("#f-city").input_value(), profile["city"])
            self.assertEqual(page.locator("#f-birthplace").input_value(), "Potsdam")
            self.assertEqual(page.locator("#f-linkedin").input_value(), profile["linkedin_url"])
            self.assertEqual(page.locator("#f-github").input_value(), profile["github_url"])
            self.assertEqual(page.locator("#f-portfolio").input_value(), profile["portfolio_url"])
            self.assertEqual(page.locator("#f-uni").input_value(), profile["university"])
            self.assertEqual(page.locator("#f-semester").input_value(), profile["semester"])
            self.assertEqual(page.locator("#f-hours").input_value(), profile["weekly_hours_num"])
            self.assertEqual(page.locator("#f-wage").input_value(), kit["expected_wage_num"])
            self.assertEqual(page.locator("#f-grad").input_value(), "2027-09")
            self.assertEqual(page.locator("#f-avail").input_value(), profile["availability"])
            self.assertEqual(page.locator("#f-cover").input_value(), kit["cover_letter_text"])

            # <select> assertions
            self.assertEqual(page.locator("#s-salutation").input_value(), "mr")
            self.assertEqual(page.locator("#s-gender").input_value(), "male")
            self.assertEqual(page.locator("#s-country").input_value(), "DE")
            self.assertEqual(page.locator("#s-citizen").input_value(), "de")
            self.assertEqual(page.locator("#s-degree").input_value(), "bachelor")

            # Radio assertions (including visa sponsorship inversion)
            self.assertTrue(page.locator('input[name="work_auth"][value="yes"]').is_checked())
            self.assertTrue(page.locator('input[name="visa_sponsor"][value="no"]').is_checked())
            self.assertTrue(page.locator('input[name="itar"][value="no"]').is_checked())
            self.assertTrue(page.locator('input[name="reloc"][value="nein"]').is_checked())

            # GDPR checkbox untouched
            self.assertFalse(page.locator("#gdpr-consent").is_checked())

            # Async ARIA combobox assertion
            self.assertEqual(page.locator("#cb-country").get_attribute("data-selected"), "DE")
            self.assertEqual(page.locator("#cb-country").inner_text().strip(), "Deutschland")

            # File upload assertions (CV + join.com 'other' multi-slot)
            cv_files = page.evaluate(
                "() => Array.from(document.getElementById('file-cv').files).map(f => f.name)"
            )
            other_files = page.evaluate(
                "() => Array.from(document.getElementById('file-other').files).map(f => f.name)"
            )
            self.assertEqual(cv_files, [kit["cv_filename"]])
            self.assertEqual(other_files, [kit["cover_filename"], kit["transcript_filename"]])
        finally:
            page.close()

    def test_other_single_file_slot_attaches_cover_first(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        pdfs = build_mock_pdfs()

        html = """
        <div><span>Lebenslauf</span><input type="file" id="cv-slot"></div>
        <div><span>Weitere Dokumente</span><input type="file" id="other-single"></div>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit, pdfs}) => await autofillInPage(kit, pdfs, false, true)",
                {"kit": kit, "pdfs": pdfs},
            )
            self.assertEqual(res["filesAttached"], 2)
            other_files = page.evaluate(
                "() => Array.from(document.getElementById('other-single').files).map(f => f.name)"
            )
            self.assertEqual(other_files, [kit["cover_filename"]])
        finally:
            page.close()

    def test_autofill_isolated_serialization_no_external_deps(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        pdfs = build_mock_pdfs()

        # Extract autofillInPage.toString() from a loader page
        loader_page = self.browser.new_page()
        try:
            loader_page.set_content("<html><body></body></html>")
            loader_page.add_script_tag(path=str(POPUP_JS_PATH))
            fn_str = loader_page.evaluate("() => autofillInPage.toString()")
        finally:
            loader_page.close()

        # Execute serialized function in a completely fresh page WITHOUT popup.js
        isolated_page = self.browser.new_page()
        try:
            isolated_page.set_content(
                """
                <form>
                  <label for="fn">Vorname</label><input id="fn" type="text">
                  <label for="li">LinkedIn</label><input id="li" type="url">
                  <label for="sal">Anrede</label>
                  <select id="sal"><option value="">--</option><option value="mr">Mr.</option></select>
                  <fieldset>
                    <legend>Require visa sponsorship?</legend>
                    <label><input type="radio" name="sp" value="yes">Yes</label>
                    <label><input type="radio" name="sp" value="no">No</label>
                  </fieldset>
                  <div><label>Lebenslauf</label><input id="fcv" type="file"></div>
                </form>
                """
            )
            res = isolated_page.evaluate(
                f"async ({{kit, pdfs}}) => {{ const fn = ({fn_str}); return await fn(kit, pdfs, true, true); }}",
                {"kit": kit, "pdfs": pdfs},
            )
            self.assertEqual(res["filled"], 4)
            self.assertEqual(res["filesAttached"], 1)
            self.assertEqual(isolated_page.locator("#fn").input_value(), profile["first_name"])
            self.assertEqual(isolated_page.locator("#li").input_value(), profile["linkedin_url"])
            self.assertEqual(isolated_page.locator("#sal").input_value(), "mr")
            self.assertTrue(isolated_page.locator('input[name="sp"][value="no"]').is_checked())
        finally:
            isolated_page.close()

    def test_match_application_to_tab(self):
        apps = [
            {
                "id": 10,
                "company": "Acme Robotics GmbH",
                "position": "Working Student",
                "status": "Beworben",
                "job_url": "https://boards.greenhouse.io/acmerobotics/jobs/999",
            },
            {
                "id": 11,
                "company": "Acme Robotics GmbH",
                "position": "Werkstudent ML",
                "status": "Entwurf",
                "job_url": "https://stepstone.de/stellenangebote--123",
            },
            {
                "id": 12,
                "company": "Beta Systems AG",
                "position": "Software Intern",
                "status": "Absage",
                "job_url": "https://join.com/companies/betasystems/jobs/555",
            },
            {
                "id": 13,
                "company": "Gamma Cloud SE",
                "position": "Backend Werkstudent",
                "status": "Entwurf",
                "job_url": "https://join.com/companies/gammacloud/jobs/777",
            },
        ]

        page = self.browser.new_page()
        try:
            page.set_content("<html><body></body></html>")
            page.add_script_tag(path=str(POPUP_JS_PATH))

            # 1. Email-opened join.com URL/title matching company name, preferring Entwurf over Beworben
            m1 = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/acme-robotics/jobs/8888/apply', 'Working Student at Acme Robotics')",
                {"apps": apps},
            )
            self.assertIsNotNone(m1)
            self.assertEqual(m1["app"]["id"], 11)
            self.assertEqual(m1["reason"], "company")

            # 2. Exact / host+path URL match against app.job_url
            m2 = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/gammacloud/jobs/777?utm_source=email', 'Application Form')",
                {"apps": apps},
            )
            self.assertIsNotNone(m2)
            self.assertEqual(m2["app"]["id"], 13)
            self.assertEqual(m2["reason"], "url")

            # 3. Entwurf preferred over Beworben even with same company; Absage deprioritized
            apps_priority = [
                {"id": 21, "company": "Nova Tech GmbH", "position": "A", "status": "Absage", "job_url": None},
                {"id": 22, "company": "Nova Tech GmbH", "position": "B", "status": "Beworben", "job_url": None},
                {"id": 23, "company": "Nova Tech GmbH", "position": "C", "status": "Entwurf", "job_url": None},
            ]
            m3 = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://careers.example.com/apply', 'Nova Tech — Application')",
                {"apps": apps_priority},
            )
            self.assertIsNotNone(m3)
            self.assertEqual(m3["app"]["id"], 23)

            # 4. Unmatched tab returns null
            m4 = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://news.ycombinator.com/', 'Hacker News')",
                {"apps": apps},
            )
            self.assertIsNone(m4)
        finally:
            page.close()

    def test_popup_ui_r1_selector_and_fill_flow(self):
        profile = load_example_profile()
        kit_active = build_mock_kit(profile)
        kit_active["app_id"] = 1
        kit_active["company"] = "Stale Corp AG"

        kit_matched = build_mock_kit(profile)
        kit_matched["app_id"] = 2
        kit_matched["company"] = "Email Match GmbH"
        kit_matched["position"] = "Werkstudent Python"

        apps = [
            {
                "id": 2,
                "company": "Email Match GmbH",
                "position": "Werkstudent Python",
                "status": "Entwurf",
                "job_url": "https://stepstone.de/foo",
            },
            {
                "id": 1,
                "company": "Stale Corp AG",
                "position": "Frontend Intern",
                "status": "Entwurf",
                "job_url": "https://example.com/stale",
            },
        ]

        page = self.browser.new_page()
        try:
            page.add_init_script(
                f"""
                window.__fetchCalls = [];
                window.__execCalls = [];
                const mockApps = {json.dumps(apps)};
                const mockKits = {{
                  "1": {json.dumps(kit_active)},
                  "2": {json.dumps(kit_matched)},
                  "active": {json.dumps(kit_active)}
                }};
                window.chrome = {{
                  tabs: {{
                    query: async () => [{{ id: 99, url: "https://join.com/companies/email-match/jobs/42", title: "Email Match - Apply" }}]
                  }},
                  scripting: {{
                    executeScript: async (opts) => {{
                      window.__execCalls.push({{ tabId: opts.target.tabId, appId: opts.args[0].app_id }});
                      return [{{ result: {{ filled: 5, filesAttached: 1 }} }}];
                    }}
                  }}
                }};
                window.fetch = async (url, init) => {{
                  window.__fetchCalls.push({{ url: String(url), method: (init && init.method) || "GET" }});
                  const u = String(url);
                  if (u.endsWith("/api/applications")) {{
                    return {{ ok: true, status: 200, json: async () => mockApps }};
                  }}
                  if (u.endsWith("/api/apply-kit/2")) {{
                    return {{ ok: true, status: 200, json: async () => mockKits["2"] }};
                  }}
                  if (u.endsWith("/api/apply-kit/1")) {{
                    return {{ ok: true, status: 200, json: async () => mockKits["1"] }};
                  }}
                  if (u.endsWith("/api/apply-kit/active")) {{
                    return {{ ok: true, status: 200, json: async () => mockKits["active"] }};
                  }}
                  if (u.includes("/api/apply-kit/select/")) {{
                    return {{ ok: true, status: 200, json: async () => mockKits["1"] }};
                  }}
                  return {{ ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) }};
                }};
                """
            )
            page.goto(POPUP_HTML_PATH.as_uri())
            page.wait_for_function("() => document.getElementById('appSelect').value === '2'")

            self.assertIn("Auto-erkannt", page.locator("#matchBadge").text_content())
            self.assertEqual(page.locator("#appSelect").input_value(), "2")

            # Click fillBtn -> must fetch /api/apply-kit/2 (never /active!)
            page.locator("#fillBtn").click()
            page.wait_for_function("() => window.__execCalls.length === 1")
            exec_calls = page.evaluate("() => window.__execCalls")
            self.assertEqual(exec_calls[0]["appId"], 2)

            # Switch dropdown manually to ID 1 -> badge becomes Manuell, fillBtn uses ID 1
            page.locator("#appSelect").select_option("1")
            page.wait_for_function("() => document.getElementById('matchBadge').textContent.includes('Manuell')")
            page.locator("#fillBtn").click()
            page.wait_for_function("() => window.__execCalls.length === 2")
            exec_calls = page.evaluate("() => window.__execCalls")
            self.assertEqual(exec_calls[1]["appId"], 1)
        finally:
            page.close()

    def test_popup_ui_unmatched_fallback_and_mark_done(self):
        profile = load_example_profile()
        kit_active = build_mock_kit(profile)
        kit_active["app_id"] = 1
        kit_active["company"] = "Active Fallback GmbH"
        kit_active["position"] = "Werkstudent"

        apps = [
            {
                "id": 1,
                "company": "Active Fallback GmbH",
                "position": "Werkstudent",
                "status": "Entwurf",
                "job_url": "https://example.com/active",
            }
        ]

        page = self.browser.new_page()
        try:
            page.add_init_script(
                f"""
                window.__copied = [];
                Object.defineProperty(navigator, "clipboard", {{
                  value: {{ writeText: async (t) => window.__copied.push(t) }},
                  configurable: true
                }});
                const mockApps = {json.dumps(apps)};
                const mockKit = {json.dumps(kit_active)};
                window.chrome = {{
                  tabs: {{
                    query: async () => [{{ id: 10, url: "https://unrelated.example.org/", title: "Unrelated Page" }}]
                  }},
                  scripting: {{
                    executeScript: async () => [{{ result: {{ filled: 0, filesAttached: 0 }} }}]
                  }}
                }};
                window.fetch = async (url, init) => {{
                  const u = String(url);
                  if (u.endsWith("/api/applications")) {{
                    return {{ ok: true, status: 200, json: async () => mockApps }};
                  }}
                  if (u.endsWith("/api/apply-kit/active")) {{
                    return {{ ok: true, status: 200, json: async () => mockKit }};
                  }}
                  if (u.endsWith("/api/applications/1/mark-applied")) {{
                    return {{ ok: true, status: 200, json: async () => ({{ new_status: "Beworben" }}) }};
                  }}
                  return {{ ok: false, status: 404 }};
                }};
                """
            )
            page.goto(POPUP_HTML_PATH.as_uri())
            page.wait_for_function("() => document.getElementById('appSelect').value === '1'")

            self.assertIn("Zuletzt aktiv", page.locator("#matchBadge").text_content())

            page.locator("#snippetsFold summary").click()
            page.locator("#cpEmail").click()
            page.locator("#cpCover").click()
            copied = page.evaluate("() => window.__copied")
            self.assertEqual(copied, [profile["apply_email"], kit_active["cover_letter_text"]])

            page.locator("#markDoneBtn").click()
            page.wait_for_function("() => document.getElementById('markDoneBtn').innerText.includes('markiert')")
            opt_text = page.locator("#appSelect option[value='1']").inner_text()
            self.assertIn("[Beworben]", opt_text)
        finally:
            page.close()

    def test_searchable_input_combobox_and_aria_describedby(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)

        html = """
        <form>
          <div>
            <span id="uni-hint">Name Ihrer Hochschule / Universität</span>
            <input id="cb-uni" type="text" role="combobox" aria-haspopup="listbox"
                   aria-describedby="uni-hint" data-qa="university-combobox"
                   aria-controls="uni-list">
            <ul id="uni-list" role="listbox"></ul>
          </div>
        </form>
        <script>
          const inp = document.getElementById("cb-uni");
          const list = document.getElementById("uni-list");
          inp.addEventListener("input", () => {
            list.innerHTML = "";
            const opt = document.createElement("li");
            opt.setAttribute("role", "option");
            opt.textContent = "Technische Universität Berlin";
            opt.addEventListener("click", () => {
              inp.value = "Technische Universität Berlin";
              inp.setAttribute("data-picked", "yes");
            });
            list.appendChild(opt);
          });
        </script>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 1)
            self.assertEqual(page.locator("#cb-uni").input_value(), profile["university"])
            self.assertEqual(page.locator("#cb-uni").get_attribute("data-picked"), "yes")
        finally:
            page.close()

    def test_match_application_to_tab_ignores_non_http_urls(self):
        apps = [
            {
                "id": 1,
                "company": "Extensions Corp",
                "position": "Working Student",
                "status": "Entwurf",
                "job_url": "https://extensions-corp.example.com/jobs/1",
            },
            {
                "id": 2,
                "company": "Blank Settings GmbH",
                "position": "Working Student",
                "status": "Entwurf",
                "job_url": "https://blank-settings.example.com/jobs/2",
            },
        ]
        page = self.browser.new_page()
        try:
            page.set_content("<html><body></body></html>")
            page.add_script_tag(path=str(POPUP_JS_PATH))
            for url, title in [
                ("chrome://extensions", "Extensions"),
                ("chrome-extension://abcdef/popup.html", "Extensions Corp"),
                ("about:blank", "Blank Settings"),
                ("edge://settings", "Settings"),
                ("file:///tmp/extensions.html", "Extensions Corp"),
                ("", "Extensions Corp"),
                (None, "Extensions Corp"),
            ]:
                res = page.evaluate(
                    "({apps, url, title}) => matchApplicationToTab(apps, url, title)",
                    {"apps": apps, "url": url, "title": title},
                )
                self.assertIsNone(res, f"Expected null for non-http(s) URL {url!r}")
        finally:
            page.close()

    def test_weekly_hours_german_label_variants(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        html = """
        <form>
          <label for="wh1">Wöchentliche Arbeitszeit (Stunden)</label><input id="wh1" type="number">
          <label for="wh2">Wochenarbeitszeit</label><input id="wh2" type="text">
          <label for="wh3">Stunden/Woche</label><input id="wh3" type="number">
          <label for="wh4">Std./Woche</label><input id="wh4" type="number">
          <label for="wh5">Std/Woche</label><input id="wh5" type="number">
          <label for="wh6">Weekly Hours</label><input id="wh6" type="number">
        </form>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 6)
            for field_id in ("wh1", "wh2", "wh3", "wh4", "wh5", "wh6"):
                self.assertEqual(
                    page.locator(f"#{field_id}").input_value(),
                    str(profile["weekly_hours_num"]),
                )
        finally:
            page.close()

    def test_two_column_row_and_compact_section_no_sibling_bleed(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        html = """
        <form>
          <div class="row">
            <div class="col"><label for="c-fn">First Name</label><input id="c-fn" type="text"></div>
            <div class="col"><label for="c-ln">Last Name</label><input id="c-ln" type="text"></div>
          </div>
          <div class="row">
            <div class="col"><label for="c-zip">ZIP / PLZ</label><input id="c-zip" type="text"></div>
            <div class="col"><label for="c-city">City / Stadt</label><input id="c-city" type="text"></div>
          </div>
          <div class="row">
            <div class="col"><label for="c-cit">Citizenship</label><input id="c-cit" type="text"></div>
            <div class="col"><label for="c-cnt">Country</label><input id="c-cnt" type="text"></div>
          </div>
          <div class="row">
            <div class="col"><label for="c-hrs">Weekly Hours</label><input id="c-hrs" type="number"></div>
            <div class="col"><label for="c-wage">Salary Expectation</label><input id="c-wage" type="number"></div>
          </div>

          <div class="section">
            <h3>Kontakt</h3>
            <div class="field"><label for="s-email">E-Mail</label><input id="s-email" type="text"></div>
            <div class="field"><label for="s-phone">Telefon</label><input id="s-phone" type="text"></div>
          </div>
          <section class="links">
            <div class="field"><label for="s-li">LinkedIn</label><input id="s-li" type="url"></div>
            <div class="field"><label for="s-gh">GitHub</label><input id="s-gh" type="url"></div>
            <div class="field"><label for="s-pf">Portfolio</label><input id="s-pf" type="url"></div>
          </section>
          <div class="card">
            <div class="field"><label for="s-deg">Studiengang</label><input id="s-deg" type="text"></div>
            <div class="field"><label for="s-sem">Fachsemester</label><input id="s-sem" type="text"></div>
            <div class="field"><label for="s-uni">Universität</label><input id="s-uni" type="text"></div>
          </div>
        </form>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 16)
            self.assertEqual(page.locator("#c-fn").input_value(), profile["first_name"])
            self.assertEqual(page.locator("#c-ln").input_value(), profile["last_name"])
            self.assertEqual(page.locator("#c-zip").input_value(), profile["zip"])
            self.assertEqual(page.locator("#c-city").input_value(), profile["city"])
            self.assertEqual(page.locator("#c-cit").input_value(), profile["citizenship"])
            self.assertEqual(page.locator("#c-cnt").input_value(), profile["country"])
            self.assertEqual(page.locator("#c-hrs").input_value(), profile["weekly_hours_num"])
            self.assertEqual(page.locator("#c-wage").input_value(), kit["expected_wage_num"])
            self.assertEqual(page.locator("#s-email").input_value(), profile["apply_email"])
            self.assertEqual(page.locator("#s-phone").input_value(), profile["phone"])
            self.assertEqual(page.locator("#s-li").input_value(), profile["linkedin_url"])
            self.assertEqual(page.locator("#s-gh").input_value(), profile["github_url"])
            self.assertEqual(page.locator("#s-pf").input_value(), profile["portfolio_url"])
            self.assertEqual(page.locator("#s-deg").input_value(), profile["degree"])
            self.assertEqual(page.locator("#s-sem").input_value(), profile["semester"])
            self.assertEqual(page.locator("#s-uni").input_value(), profile["university"])
        finally:
            page.close()

    def test_deep_react_4_to_6_div_wrappers_without_label_for(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        html = """
        <form>
          <div class="field-group">
            <div class="lbl"><span>Vorname</span></div>
            <div class="w1"><div class="w2"><div class="w3"><div class="w4"><input id="r4-fn" type="text"></div></div></div></div>
          </div>
          <div class="field-group">
            <div class="lbl"><span>Nachname</span></div>
            <div class="w1"><div class="w2"><div class="w3"><div class="w4"><div class="w5"><div class="w6"><input id="r6-ln" type="text"></div></div></div></div></div></div>
          </div>
          <div class="field-group">
            <div class="lbl"><span>LinkedIn Profil</span></div>
            <div class="w1"><div class="w2"><div class="w3"><div class="w4"><input id="r4-li" type="url"></div></div></div></div>
          </div>
        </form>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 3)
            self.assertEqual(page.locator("#r4-fn").input_value(), profile["first_name"])
            self.assertEqual(page.locator("#r6-ln").input_value(), profile["last_name"])
            self.assertEqual(page.locator("#r4-li").input_value(), profile["linkedin_url"])
        finally:
            page.close()

    def test_wait_loop_cancelled_when_app_select_switches_during_tailoring(self):
        profile = load_example_profile()
        kit_a_tailoring = build_mock_kit(profile)
        kit_a_tailoring["app_id"] = 101
        kit_a_tailoring["company"] = "Alpha GmbH"
        kit_a_tailoring["tailoring_in_progress"] = True
        kit_a_tailoring["has_tailored_pdfs"] = False
        kit_a_tailoring["cv_filename"] = "CV_A_TAILORED.pdf"

        kit_a_done = dict(kit_a_tailoring, tailoring_in_progress=False, has_tailored_pdfs=True)

        kit_b = build_mock_kit(profile)
        kit_b["app_id"] = 102
        kit_b["company"] = "Beta GmbH"
        kit_b["tailoring_in_progress"] = False
        kit_b["has_tailored_pdfs"] = True
        kit_b["cv_filename"] = "CV_B.pdf"

        apps = [
            {"id": 101, "company": "Alpha GmbH", "position": "Dev", "status": "Entwurf", "job_url": "https://join.com/companies/alpha/jobs/1"},
            {"id": 102, "company": "Beta GmbH", "position": "Dev", "status": "Entwurf", "job_url": "https://join.com/companies/beta/jobs/2"},
        ]

        page = self.browser.new_page()
        try:
            page.add_init_script(
                f"""
                window.__kit101Fetches = 0;
                window.__execLog = [];
                const mockApps = {json.dumps(apps)};
                const kitA1 = {json.dumps(kit_a_tailoring)};
                const kitA2 = {json.dumps(kit_a_done)};
                const kitB = {json.dumps(kit_b)};
                window.chrome = {{
                  tabs: {{
                    query: async () => [{{ id: 77, url: "https://join.com/companies/alpha/jobs/1", title: "Alpha GmbH" }}]
                  }},
                  scripting: {{
                    executeScript: async (opts) => {{
                      window.__execLog.push({{
                        appId: opts.args[0].app_id,
                        fillText: opts.args[2],
                        fillFiles: opts.args[3]
                      }});
                      return [{{ result: {{ filled: 2, filesAttached: 0 }} }}];
                    }}
                  }}
                }};
                window.fetch = async (url) => {{
                  const u = String(url);
                  if (u.endsWith("/api/applications")) {{
                    return {{ ok: true, status: 200, json: async () => mockApps }};
                  }}
                  if (u.endsWith("/api/apply-kit/101")) {{
                    window.__kit101Fetches++;
                    const kit = window.__kit101Fetches >= 3 ? kitA2 : kitA1;
                    return {{ ok: true, status: 200, json: async () => kit }};
                  }}
                  if (u.endsWith("/api/apply-kit/102")) {{
                    return {{ ok: true, status: 200, json: async () => kitB }};
                  }}
                  if (u.includes("/api/apply-kit/select/")) {{
                    return {{ ok: true, status: 200, json: async () => kitB }};
                  }}
                  return {{ ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) }};
                }};
                """
            )
            page.goto(POPUP_HTML_PATH.as_uri())
            page.wait_for_function("() => document.getElementById('appSelect').value === '101'")

            page.locator("#fillBtn").click()
            page.wait_for_function("() => window.__execLog.length === 1")

            # Immediately switch to App 102 while App 101 polling was armed
            page.locator("#appSelect").select_option("102")
            page.wait_for_function("() => document.getElementById('pdfStatusBadge').innerText.includes('CV_B.pdf')")

            # Wait past 1500ms interval to confirm App 101's wait loop does NOT resurrect or attach PDFs
            page.wait_for_timeout(1800)

            self.assertEqual(page.locator("#appSelect").input_value(), "102")
            self.assertIn("CV_B.pdf", page.locator("#pdfStatusBadge").inner_text())
            exec_log = page.evaluate("() => window.__execLog")
            self.assertEqual(len(exec_log), 1)
            self.assertEqual(exec_log[0]["appId"], 101)
            self.assertFalse(exec_log[0]["fillFiles"])
        finally:
            page.close()

    def test_hardening_birth_city_degree_separation_umlaut_slug_and_prefixed_sponsorship(self):
        profile = load_example_profile()
        profile["place_of_birth"] = "Potsdam"
        profile["work_authorization"] = "Ja, unbefristet"
        kit = build_mock_kit(profile)

        html = """
        <form>
          <label for="bc">Birth City</label><input id="bc" type="text">
          <label for="cob">City of Birth</label><input id="cob" type="text">
          <label for="deg">Degree</label>
          <select id="deg">
            <option value="">Select</option>
            <option value="ba">Bachelor of Arts</option>
            <option value="bsc">Bachelor of Science</option>
          </select>
          <fieldset>
            <legend>Do you need a visa or sponsorship to work in Germany?</legend>
            <label><input type="radio" name="spons" value="yes"> Yes</label>
            <label><input type="radio" name="spons" value="no"> No</label>
          </fieldset>
          <fieldset>
            <legend>Are you authorized to work in Germany?</legend>
            <label><input type="radio" name="auth" value="yes"> Yes</label>
            <label><input type="radio" name="auth" value="no"> No</label>
          </fieldset>
        </form>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 5)
            self.assertEqual(page.locator("#bc").input_value(), "Potsdam")
            self.assertEqual(page.locator("#cob").input_value(), "Potsdam")
            self.assertEqual(page.locator("#deg").input_value(), "bsc")
            self.assertTrue(page.locator('input[name="spons"][value="no"]').is_checked())
            self.assertTrue(page.locator('input[name="auth"][value="yes"]').is_checked())

            # Umlaut slug matching in matchApplicationToTab
            apps = [
                {"id": 1, "company": "Müller GmbH", "position": "Working Student", "status": "Entwurf", "job_url": None},
            ]
            matched = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://join.com/companies/mueller/jobs/999', 'Working Student')",
                {"apps": apps},
            )
            self.assertIsNotNone(matched)
            self.assertEqual(matched["app"]["id"], 1)
        finally:
            page.close()

    def test_honeypot_hidden_inputs_and_newsletter_forms_skipped_and_mailto_detected(self):
        kit = build_mock_kit(load_example_profile())
        html = """
        <form action="/apply" id="job-apply-form">
          <label for="fn">First Name</label><input id="fn" type="text">
          <input id="hp1" name="arbeitnow_name_tNWCJDGq" type="text" style="display:none">
          <input id="hp2" name="your_name_trap" type="text" style="position:absolute; left:-9999px;">
        </form>
        <form action="/newsletter/subscribe" id="nl-form">
          <input id="nl_email" name="email" type="email" placeholder="Newsletter E-Mail">
        </form>
        <a href="mailto:hello@example.com">Contact</a>
        <a href="mailto:jobs@acme-ml.example">Apply now</a>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 1)
            self.assertEqual(page.locator("#fn").input_value(), "Max")
            self.assertEqual(page.locator("#hp1").input_value(), "")
            self.assertEqual(page.locator("#hp2").input_value(), "")
            self.assertEqual(page.locator("#nl_email").input_value(), "")

            mailto = page.evaluate("() => detectMailtoInPage()")
            self.assertIsNotNone(mailto)
            self.assertEqual(mailto["email"], "jobs@acme-ml.example")
        finally:
            page.close()

    def test_issue_17_pdf_badge_missing_cv_and_verified_no_double_cv_upload(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)
        pdfs = build_mock_pdfs()

        page = self.browser.new_page()
        try:
            page.set_content(
                """
                <div id="pdfStatusBadge"></div>
                <form>
                  <div><label>Lebenslauf / CV</label><input id="slot-cv" type="file"></div>
                  <div><label>Unterlagen / Documents</label><input id="slot-bundle" type="file" multiple></div>
                  <div><label>Rejected Slot</label><input id="slot-reject" type="file"></div>
                </form>
                <script>
                  document.getElementById("slot-reject").addEventListener("change", (e) => {
                    e.target.value = "";
                  });
                </script>
                """
            )
            page.add_script_tag(path=str(POPUP_JS_PATH))

            # 1. updatePdfBadge checks kit.cv_url
            kit_no_cv = dict(kit, cv_url="", has_tailored_pdfs=False, tailoring_in_progress=False)
            page.evaluate("(k) => updatePdfBadge(k)", kit_no_cv)
            self.assertEqual(page.locator("#pdfStatusBadge").text_content(), "Kein Lebenslauf hinterlegt")

            kit_master_cv = dict(kit, cv_url="/output/cv.pdf", has_tailored_pdfs=False, tailoring_in_progress=False)
            page.evaluate("(k) => updatePdfBadge(k)", kit_master_cv)
            self.assertEqual(page.locator("#pdfStatusBadge").text_content(), "Standard Master-PDFs aktiv")

            # 2. No double-attaching CV to bundle slot when dedicated CV slot exists;
            #    rejected upload (cleared on change) is NOT counted.
            res = page.evaluate(
                "async ({kit, pdfs}) => await autofillInPage(kit, pdfs, false, true)",
                {"kit": kit, "pdfs": pdfs},
            )
            cv_files = page.evaluate("() => Array.from(document.getElementById('slot-cv').files).map(f => f.name)")
            bundle_files = page.evaluate("() => Array.from(document.getElementById('slot-bundle').files).map(f => f.name)")
            reject_files = page.evaluate("() => Array.from(document.getElementById('slot-reject').files).map(f => f.name)")

            self.assertEqual(cv_files, [kit["cv_filename"]])
            self.assertEqual(bundle_files, [kit["cover_filename"], kit["transcript_filename"]])
            self.assertEqual(reject_files, [])
            self.assertEqual(res["filesAttached"], 3)
        finally:
            page.close()

    def test_issue_18_and_4_field_semantics_dates_phone_street_split_and_mat_select(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)

        html = """
        <header>
          <input id="hdr-search" type="search" placeholder="Suche">
          <input id="hdr-email" type="email" placeholder="Login E-Mail">
        </header>
        <main>
          <form id="lumas-stepstone-form">
            <input id="job-alert-mail" type="email" name="job_alert_email" placeholder="Job-Alert E-Mail">
            <div style="display:none"><input id="hidden-city" type="text" name="city"></div>

            <div>
              <label for="cc">Vorwahl / Country Code</label>
              <select id="cc" name="country_code">
                <option value="">--</option>
                <option value="+43">Österreich (+43)</option>
                <option value="+49">Deutschland (+49)</option>
              </select>
              <label for="ph">Telefonnummer</label>
              <input id="ph" type="tel" name="phone">
            </div>

            <div>
              <label for="d-iso">Startdatum</label>
              <input id="d-iso" type="date" name="start_date">
            </div>
            <div>
              <label for="d-txt">Frühestes Eintrittsdatum (TT.MM.JJJJ)</label>
              <input id="d-txt" type="text" name="entry_date" placeholder="TT.MM.JJJJ">
            </div>

            <div>
              <label for="st">Straße</label>
              <input id="st" type="text" name="street">
              <label for="hnr">Hausnummer</label>
              <input id="hnr" type="text" name="house_number">
            </div>
            <div>
              <label for="addr-city">Wohnort (Adresse)</label>
              <input id="addr-city" type="text" name="address_city">
            </div>

            <mat-form-field>
              <mat-label>Anrede</mat-label>
              <mat-select id="mat-sal" aria-label="Anrede">
                <span>Bitte wählen</span>
              </mat-select>
            </mat-form-field>
          </form>
        </main>
        <footer>
          <input id="ftr-nl" type="email" name="newsletter" placeholder="Newsletter">
        </footer>
        <div class="cdk-overlay-container" style="display:none">
          <div class="mat-mdc-select-panel" role="listbox">
            <mat-option role="option" data-value="frau">Frau</mat-option>
            <mat-option role="option" data-value="herr">Herr</mat-option>
          </div>
        </div>
        <script>
          const matSal = document.getElementById("mat-sal");
          const overlay = document.querySelector(".cdk-overlay-container");
          matSal.addEventListener("click", () => {
            overlay.style.display = "block";
          });
          for (const opt of document.querySelectorAll("mat-option")) {
            opt.addEventListener("click", () => {
              matSal.textContent = opt.textContent;
              matSal.setAttribute("data-selected", opt.getAttribute("data-value"));
              overlay.style.display = "none";
            });
          }
        </script>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            # Only the 8 visible application fields should be counted
            self.assertEqual(res["filled"], 8)

            # Chrome / search / newsletter / job-alert / hidden skipped
            self.assertEqual(page.locator("#hdr-search").input_value(), "")
            self.assertEqual(page.locator("#hdr-email").input_value(), "")
            self.assertEqual(page.locator("#job-alert-mail").input_value(), "")
            self.assertEqual(page.locator("#hidden-city").input_value(), "")
            self.assertEqual(page.locator("#ftr-nl").input_value(), "")

            # Country code selected & +49 stripped from phone
            self.assertEqual(page.locator("#cc").input_value(), "+49")
            self.assertEqual(page.locator("#ph").input_value(), "170 1234567")

            # Date formatting: YYYY-MM-DD for input[type="date"], TT.MM.JJJJ for text date
            self.assertRegex(page.locator("#d-iso").input_value(), r"^\d{4}-\d{2}-\d{2}$")
            self.assertRegex(page.locator("#d-txt").input_value(), r"^\d{2}\.\d{2}\.\d{4}$")

            # Street / house number split & city never overwritten with street
            self.assertEqual(page.locator("#st").input_value(), "Musterstraße")
            self.assertEqual(page.locator("#hnr").input_value(), "1")
            self.assertEqual(page.locator("#addr-city").input_value(), profile["city"])

            # mat-select filled
            self.assertEqual(page.locator("#mat-sal").get_attribute("data-selected"), "herr")
        finally:
            page.close()

    def test_issue_26_short_companies_stepstone_uuid_and_zero_fill_hints(self):
        apps = [
            {
                "id": 1,
                "company": "IVU Traffic Technologies AG",
                "position": "Werkstudent Softwareentwicklung",
                "status": "Entwurf",
                "job_url": "https://ivu.de/karriere/1",
            },
            {
                "id": 2,
                "company": "WTG Holding GmbH",
                "position": "Working Student IT",
                "status": "Entwurf",
                "job_url": "https://wtg.example/jobs/2",
            },
            {
                "id": 3,
                "company": "E.DIS Netz GmbH",
                "position": "Werkstudent Datenanalyse",
                "status": "Entwurf",
                "job_url": "https://e-dis.de/jobs/3",
            },
            {
                "id": 4,
                "company": "Stealth Example AG",
                "position": "Werkstudent Backend Python",
                "status": "Entwurf",
                "job_url": "https://www.stepstone.de/stellenangebote--Werkstudent-Backend-Python--999-inline.html",
            },
        ]

        page = self.browser.new_page()
        try:
            page.set_content("<html><body></body></html>")
            page.add_script_tag(path=str(POPUP_JS_PATH))

            # <4-char companies
            m_ivu = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://jobs.example.com/apply', 'Softwareentwicklung bei IVU')",
                {"apps": apps},
            )
            self.assertIsNotNone(m_ivu)
            self.assertEqual(m_ivu["app"]["id"], 1)

            m_wtg = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://jobs.example.com/apply', 'IT bei WTG')",
                {"apps": apps},
            )
            self.assertIsNotNone(m_wtg)
            self.assertEqual(m_wtg["app"]["id"], 2)

            m_edis = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://karriere.e-dis.de/stellen/99', 'Bewerbung')",
                {"apps": apps},
            )
            self.assertIsNotNone(m_edis)
            self.assertEqual(m_edis["app"]["id"], 3)

            # StepStone Smart-Apply UUID URL matched via position tokens in tabTitle
            m_ss = page.evaluate(
                "({apps}) => matchApplicationToTab(apps, 'https://www.stepstone.de/smart-apply/application/550e8400-e29b-41d4-a716-446655440000', 'Werkstudent Backend Python (m/w/d) - StepStone')",
                {"apps": apps},
            )
            self.assertIsNotNone(m_ss)
            self.assertEqual(m_ss["app"]["id"], 4)
            self.assertEqual(m_ss["reason"], "position")

            # Cookie banner & unexpanded #apply trigger hints when filled === 0
            page.set_content('<div><a href="#apply">Jetzt bewerben</a></div>')
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res_apply = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": build_mock_kit(load_example_profile())},
            )
            self.assertEqual(res_apply["filled"], 0)
            self.assertEqual(res_apply["hint"], "apply_trigger")

            page.set_content('<div id="onetrust-banner-sdk">Cookies akzeptieren</div>')
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res_cookie = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": build_mock_kit(load_example_profile())},
            )
            self.assertEqual(res_cookie["filled"], 0)
            self.assertEqual(res_cookie["hint"], "cookie")
        finally:
            page.close()

    def test_edge_cases_search_label_dial_prefix_address_locality_mat_label_and_popup_hints(self):
        profile = load_example_profile()
        kit = build_mock_kit(profile)

        html = """
        <form>
          <input id="q-search" type="text" name="q" placeholder="Suche">
          <label for="ja-lbl">Job-Alert per E-Mail</label><input id="ja-lbl" type="email">

          <select id="dial-prefix" name="prefix">
            <option value="">--</option>
            <option value="+43">Austria (+43)</option>
            <option value="+49">Germany (+49)</option>
          </select>
          <input id="tel-main" type="tel" name="phone">

          <input id="loc-city" type="text" name="address_locality" placeholder="Ort">
          <input id="loc-state" type="text" name="address_state" placeholder="Bundesland">

          <mat-form-field>
            <mat-label>Anrede</mat-label>
            <mat-select id="mat-no-aria">
              <span>Bitte wählen</span>
            </mat-select>
          </mat-form-field>
        </form>
        <div class="cdk-overlay-container" style="display:none">
          <div class="mat-mdc-select-panel" role="listbox">
            <mat-option role="option" data-value="frau">Frau</mat-option>
            <mat-option role="option" data-value="herr">Herr</mat-option>
          </div>
        </div>
        <script>
          const matSal = document.getElementById("mat-no-aria");
          const overlay = document.querySelector(".cdk-overlay-container");
          matSal.addEventListener("click", () => { overlay.style.display = "block"; });
          for (const opt of document.querySelectorAll("mat-option")) {
            opt.addEventListener("click", () => {
              matSal.textContent = opt.textContent;
              matSal.setAttribute("data-selected", opt.getAttribute("data-value"));
              overlay.style.display = "none";
            });
          }
        </script>
        """
        page = self.browser.new_page()
        try:
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            res = page.evaluate(
                "async ({kit}) => await autofillInPage(kit, null, true, false)",
                {"kit": kit},
            )
            self.assertEqual(res["filled"], 4)
            self.assertEqual(page.locator("#q-search").input_value(), "")
            self.assertEqual(page.locator("#ja-lbl").input_value(), "")
            self.assertEqual(page.locator("#dial-prefix").input_value(), "+49")
            self.assertEqual(page.locator("#tel-main").input_value(), "170 1234567")
            self.assertEqual(page.locator("#loc-city").input_value(), profile["city"])
            self.assertEqual(page.locator("#loc-state").input_value(), "")
            self.assertEqual(page.locator("#mat-no-aria").get_attribute("data-selected"), "herr")
        finally:
            page.close()

        # Verify fillBtn.onclick renders clear status hints in popup.html for apply_trigger and cookie
        apps = [
            {"id": 1, "company": "Test GmbH", "position": "Werkstudent", "status": "Entwurf", "job_url": "https://example.com/1"}
        ]
        for hint_val, expected_substr in [
            ("apply_trigger", "Jetzt bewerben"),
            ("cookie", "Cookie-Banner"),
        ]:
            popup_page = self.browser.new_page()
            try:
                popup_page.add_init_script(
                    f"""
                    const mockApps = {json.dumps(apps)};
                    const mockKit = {json.dumps(kit)};
                    window.chrome = {{
                      tabs: {{
                        query: async () => [{{ id: 1, url: "https://example.com/1", title: "Test GmbH" }}]
                      }},
                      scripting: {{
                        executeScript: async () => [{{ result: {{ filled: 0, filesAttached: 0, hint: {json.dumps(hint_val)} }} }}]
                      }}
                    }};
                    window.fetch = async (url) => {{
                      const u = String(url);
                      if (u.endsWith("/api/applications")) return {{ ok: true, status: 200, json: async () => mockApps }};
                      if (u.includes("/api/apply-kit/")) return {{ ok: true, status: 200, json: async () => mockKit }};
                      return {{ ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) }};
                    }};
                    """
                )
                popup_page.goto(POPUP_HTML_PATH.as_uri())
                popup_page.wait_for_function("() => document.getElementById('appSelect').value === '1'")
                popup_page.locator("#fillBtn").click()
                popup_page.wait_for_function(
                    f"() => document.getElementById('statusMsg').textContent.includes({json.dumps(expected_substr)})"
                )
                self.assertIn(expected_substr, popup_page.locator("#statusMsg").text_content())
            finally:
                popup_page.close()


if __name__ == "__main__":
    unittest.main()
