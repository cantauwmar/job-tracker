import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import harness.pdf_fallback as pdf_fallback
import harness.tailor as tailor


class TestTailorCustomProjects(unittest.TestCase):
    def test_cv_builder_projects_without_name_and_with_alias_key_do_not_crash_or_overwrite(self):
        fake_profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika@example.com",
            "degree": "B.Sc. Informatik",
            "university": "TU Beispiel",
            "projects": [
                {
                    "key": "job_tracker",
                    "title": "BerlinTransit Delay Predictor",
                    "tech": "Python, LightGBM",
                    "year": "2026",
                    "bullets": ["Echtzeit-Prognose für ÖPNV-Verspätungen."],
                },
                {
                    "title": "Eigener KI-Assistent",
                    "tech": "FastAPI, Gemini",
                    "bullets": ["Lokale PII-Pseudonymisierung umgesetzt."],
                },
            ],
        }
        with patch.object(tailor, "load_profile", return_value=fake_profile):
            projects = tailor.get_portfolio_projects(force_refresh=True)
            self.assertEqual(len(projects), 2)
            self.assertEqual(projects[0]["name"], "BerlinTransit Delay Predictor")
            self.assertEqual(projects[1]["key"], "eigener-ki-assistent")

            # Custom project with alias key must NOT be overwritten by hardcoded PROJECT_BLOCKS
            block0 = tailor.build_project_block("job_tracker", projects)
            self.assertIn("BerlinTransit Delay Predictor", block0)
            self.assertNotIn("Werkstudent Job-", block0)

            block1 = tailor.build_project_block(projects[1]["key"], projects)
            self.assertIn("Eigener KI-Assistent", block1)

            tex = tailor.render_cv_tex(None, selected_projects=[p["key"] for p in projects])
            self.assertIn("BerlinTransit Delay Predictor", tex)
            self.assertIn("Eigener KI-Assistent", tex)


class TestEscapeLatexSinglePass(unittest.TestCase):
    def test_no_double_escaping_of_braces_or_backslashes(self):
        raw = r"a \ b & c % d $ e # f _ {g} ~ ^ **fett & 100%**"
        escaped = tailor.escape_latex(raw)
        self.assertIn(r"\textbackslash{}", escaped)
        self.assertNotIn(r"\textbackslash\{\}", escaped)
        self.assertIn(r"\textasciitilde{}", escaped)
        self.assertNotIn(r"\textasciitilde\{\}", escaped)
        self.assertIn(r"\textasciicircum{}", escaped)
        self.assertNotIn(r"\textasciicircum\{\}", escaped)
        self.assertIn(r"\{g\}", escaped)
        self.assertIn(r"\&", escaped)
        self.assertIn(r"\%", escaped)
        self.assertIn(r"\$", escaped)
        self.assertIn(r"\#", escaped)
        self.assertIn(r"\_", escaped)
        self.assertIn(r"\textbf{fett \& 100\%}", escaped)

    def test_empty_input(self):
        self.assertEqual(tailor.escape_latex(""), "")


class TestCoverLetterTexPresetAndDefaults(unittest.TestCase):
    def _sample_app(self) -> tailor.TailoredApplication:
        return tailor.TailoredApplication(
            recipient_company="Beispiel GmbH",
            recipient_contact="Frau Beispiel",
            recipient_city_line="München",
            subject="Bewerbung als Sachbearbeiterin",
            salutation="Sehr geehrte Frau Beispiel,",
            paragraph_1_hook="mit meiner Erfahrung in der Sachbearbeitung...",
            paragraph_2_tech="In meinen bisherigen Stationen...",
            paragraph_3_experience="Darüber hinaus...",
            paragraph_4_closing="Ich freue mich auf ein Gespräch.",
            project_order=[],
            cv_focus_line="Kundenbetreuung, SAP",
            research_summary="Fokus auf Verwaltung.",
        )

    def test_github_only_output_when_non_empty_and_preset_show_github(self):
        base_profile = {
            "name": "Erika Mustermann",
            "street": "Beispielweg 1",
            "zip_city": "80331 München",
            "city": "München",
            "phone": "030 00000000",
            "email": "erika@example.com",
            "github_url": "https://github.com/erikamuster",
        }
        # Non-IT preset (show_github=False) must omit GitHub even when github_url is set
        with patch.object(tailor, "load_profile", return_value={**base_profile, "cv_preset": "general"}):
            tex_general = tailor.render_cover_letter_tex(self._sample_app())
        self.assertNotIn("GitHub:", tex_general)
        self.assertIn("München, den \\today", tex_general)

        # IT preset (show_github=True) with non-empty github_url must include GitHub
        with patch.object(tailor, "load_profile", return_value={**base_profile, "cv_preset": "it_engineering"}):
            tex_it = tailor.render_cover_letter_tex(self._sample_app())
        self.assertIn(r"GitHub: \href{https://github.com/erikamuster}{https://github.com/erikamuster}", tex_it)

        # IT preset with empty github_url must omit GitHub
        with patch.object(
            tailor, "load_profile", return_value={**base_profile, "cv_preset": "it_engineering", "github_url": ""}
        ):
            tex_it_empty = tailor.render_cover_letter_tex(self._sample_app())
        self.assertNotIn("GitHub:", tex_it_empty)

    def test_city_does_not_default_to_berlin(self):
        profile = {
            "name": "Erika Mustermann",
            "street": "Beispielweg 1",
            "zip_city": "20095 Hamburg",
            "phone": "030 00000000",
            "email": "erika@example.com",
            "cv_preset": "general",
        }
        with patch.object(tailor, "load_profile", return_value=profile):
            tex = tailor.render_cover_letter_tex(self._sample_app())
        self.assertNotIn("Berlin", tex)
        self.assertIn(r"\today", tex)
        self.assertNotIn(", den \\today", tex)


class TestPdfFallbackPresetHeadings(unittest.TestCase):
    def test_render_profile_cv_pdf_uses_active_preset_headings(self):
        profile = {
            "name": "Erika Mustermann",
            "cv_preset": "care_social",
            "summary": "Erfahrene Pflegefachkraft.",
            "experience": [
                {"role": "Pflegefachkraft", "organization": "Klinikum Süd", "period": "2020-2025", "bullets": ["Stationsleitung"]}
            ],
            "education": [
                {"title": "Examen Pflege", "institution": "Pflegeschule", "period": "2017-2020", "details": ""}
            ],
            "skills_languages": "Wundversorgung",
            "skills_tools": "Medifox",
            "languages": "Deutsch",
        }
        captured = {}

        def fake_render(out_path, header_title="", header_subtitle="", sections=None):
            captured["sections"] = list(sections or [])
            return out_path

        with patch.object(pdf_fallback, "render_structured_pdf", side_effect=fake_render):
            pdf_fallback.render_profile_cv_pdf(profile, "/tmp/dummy_cv.pdf")

        headings = [h for h, _ in captured["sections"]]
        self.assertIn("Berufliche Praxis & Stationen", headings)
        self.assertIn("Ausbildung & Qualifizierung", headings)
        self.assertIn("Fachkompetenzen & Dokumentation", headings)
        self.assertNotIn("Berufserfahrung", headings)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_pdf = os.path.join(tmpdir, "cv.pdf")
            res = pdf_fallback.render_profile_cv_pdf(profile, out_pdf)
            self.assertTrue(os.path.isfile(res))
            with open(res, "rb") as f:
                self.assertTrue(f.read(8).startswith(b"%PDF-1.4"))


class TestGenerateTailoredContentNeutralPromptAndPrivacy(unittest.TestCase):
    def test_prompt_is_industry_neutral_and_pii_scrubbed(self):
        profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika.mustermann@example.com",
            "phone": "030 00000000",
            "street": "Beispielweg 42",
            "city": "München",
            "cv_preset": "care_social",
            "experience": [
                {"role": "Pflegefachkraft", "organization": "Klinikum Süd", "period": "2021-2025"}
            ],
            "languages": "Deutsch, Spanisch",
            "availability": "ab 01.05.2026",
        }
        app_data = {
            "company": "Seniorenheim Sonnenschein",
            "position": "Pflegefachkraft (m/w/d)",
            "location": "München",
            "contact": "Frau Weber",
            "notes": "",
        }
        seen_prompts = []

        def fake_generate_json(prompt, schema, **kwargs):
            seen_prompts.append(prompt)
            return tailor.TailoredApplication(
                recipient_company="Seniorenheim Sonnenschein",
                recipient_contact="Frau Weber",
                recipient_city_line="München",
                subject="Bewerbung als Pflegefachkraft",
                salutation="Sehr geehrte Frau Weber,",
                paragraph_1_hook="als erfahrene Pflegefachkraft...",
                paragraph_2_tech="In meiner bisherigen Tätigkeit...",
                paragraph_3_experience="Besonders hervorheben möchte ich...",
                paragraph_4_closing="Ab 01.05.2026 stehe ich zur Verfügung.",
                project_order=[],
                cv_focus_line="Grundpflege, Dokumentation",
                research_summary="Fokus auf stationäre Pflege.",
            )

        with patch.object(tailor, "load_profile", return_value=profile), \
             patch.object(tailor, "get_portfolio_projects", return_value=[]), \
             patch.object(tailor, "generate_json", side_effect=fake_generate_json):
            result = tailor.generate_tailored_content(app_data, "Wir suchen eine Pflegefachkraft.", "")

        self.assertEqual(len(seen_prompts), 1)
        prompt_sent = seen_prompts[0]
        # Must not contain hardcoded IT/student/Berlin defaults
        for forbidden in (
            "Tech-Karriereberater",
            "GitHub-Showcases",
            "als Informatik-Student",
            "Studium",
            "Praktische IT-Erfahrung",
            "Berlin",
        ):
            self.assertNotIn(forbidden, prompt_sent)

        # Must use preset and profile fields dynamically
        self.assertIn("Pflege, Gesundheit & Soziales", prompt_sent)
        self.assertIn("Pflegefachkraft (Klinikum Süd)", prompt_sent)
        self.assertIn("München", prompt_sent)

        # Must scrub PII before sending to LLM
        for secret in ("Erika Mustermann", "erika.mustermann@example.com", "030 00000000", "Beispielweg 42"):
            self.assertNotIn(secret, prompt_sent)
        self.assertEqual(result.recipient_company, "Seniorenheim Sonnenschein")

    def test_prompt_uses_education_list_and_prefers_experience_over_legacy_internship(self):
        profile = {
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika@example.com",
            "cv_preset": "general",
            "education": [{"title": "Kauffrau für Büromanagement (IHK)", "institution": "IHK München", "period": "2019-2022"}],
            "experience": [{"role": "Teamleitung", "organization": "Verwaltung Süd", "period": "2022-2025"}],
            "internship": "Alt-Praktikum | Alt GmbH",
        }
        seen_prompts = []

        def fake_generate_json(prompt, schema, **kwargs):
            seen_prompts.append(prompt)
            return tailor.TailoredApplication(
                recipient_company="Amt Nord",
                recipient_contact="Herr Meyer",
                recipient_city_line="München",
                subject="Bewerbung",
                salutation="Sehr geehrter Herr Meyer,",
                paragraph_1_hook="mit meiner Erfahrung...",
                paragraph_2_tech="In meiner Tätigkeit...",
                paragraph_3_experience="Darüber hinaus...",
                paragraph_4_closing="Ich freue mich auf ein Gespräch.",
                project_order=[],
                cv_focus_line="Organisation",
                research_summary="Verwaltung.",
            )

        with patch.object(tailor, "load_profile", return_value=profile), \
             patch.object(tailor, "get_portfolio_projects", return_value=[]), \
             patch.object(tailor, "generate_json", side_effect=fake_generate_json):
            tailor.generate_tailored_content({"company": "Amt Nord", "position": "Sachbearbeitung"}, "", "")

        prompt_sent = seen_prompts[0]
        self.assertIn("Kauffrau für Büromanagement (IHK) / IHK München", prompt_sent)
        self.assertIn("Teamleitung (Verwaltung Süd)", prompt_sent)
        self.assertNotIn("Alt-Praktikum", prompt_sent)


class TestCoverLetterPdfLatexCompile(unittest.TestCase):
    @unittest.skipUnless(shutil.which("pdflatex"), "pdflatex not installed")
    def test_render_cover_letter_tex_compiles_for_general_and_it_presets(self):
        app = tailor.TailoredApplication(
            recipient_company="1KOMMA5\u02da & Co. GmbH",
            recipient_contact="Frau Dr. Müller",
            recipient_city_line="München",
            subject="Bewerbung (100%)",
            salutation="Sehr geehrte Frau Dr. Müller,",
            paragraph_1_hook="mit meiner Erfahrung in **SAP & DATEV**...",
            paragraph_2_tech="Details: $HOME / ~user / ^2 / {a} / 20°C…",
            paragraph_3_experience="Darüber hinaus...",
            paragraph_4_closing="Ich freue mich auf ein Gespräch.",
            project_order=[],
            cv_focus_line="Organisation",
            research_summary="Fokus.",
        )
        for preset_key, city, gh in [("general", "", ""), ("it_engineering", "Hamburg", "https://github.com/erika_muster")]:
            prof = {
                "first_name": "Erika",
                "last_name": "Mustermann",
                "street": "Beispielweg 1",
                "zip": "20095",
                "city": city,
                "phone": "030 00000000",
                "email": "erika@example.com",
                "github_url": gh,
                "cv_preset": preset_key,
            }
            with patch.object(tailor, "load_profile", return_value=prof):
                tex = tailor.render_cover_letter_tex(app)
            self.assertIn("Erika Mustermann", tex)
            self.assertIn("20095", tex)
            with tempfile.TemporaryDirectory() as tmpdir:
                tex_path = os.path.join(tmpdir, "cover.tex")
                with open(tex_path, "w", encoding="utf-8") as f:
                    f.write(tex)
                pdf_path = tailor.compile_latex(tex_path, tmpdir)
                self.assertTrue(os.path.isfile(pdf_path))
                self.assertGreater(os.path.getsize(pdf_path), 1000)

    def test_legacy_preescaped_ampersand_and_inferred_it_preset(self):
        self.assertEqual(tailor.escape_latex(r"Algorithmen \& Datenstrukturen"), r"Algorithmen \& Datenstrukturen")
        prof = {
            "name": "Erika Mustermann",
            "degree": "B.Sc. Informatik",
            "university": "TU Berlin",
            "study_focus": r"Algorithmen \& Datenstrukturen",
            "skills_languages": "Python, C",
            "github_url": "https://github.com/erika_muster",
            "portfolio_url": "https://erika.example.com",
            "projects": [
                {"title": "CAAT", "tech": "Python", "year": "2026", "bullets": ["FastAPI"]},
                {"title": "Tracker", "tech": "SQL", "year": "2025", "bullets": ["SQLite"]},
            ],
        }
        tex = tailor.render_cv_tex(profile_override=prof)
        self.assertNotIn(r"\textbackslash{}", tex)
        self.assertIn(r"\cvsection{Ausbildung}", tex)
        self.assertIn(r"\cvsection{Ausgewählte Projekte}", tex)
        self.assertIn(r"\mbox{GitHub:~\href{", tex)
        self.assertNotIn(r"Aus- \& Weiterbildung", tex)
        self.assertNotIn(r"Projekte \& Engagement", tex)
        if shutil.which("pdflatex"):
            with tempfile.TemporaryDirectory() as tmpdir:
                tex_path = os.path.join(tmpdir, "cv.tex")
                with open(tex_path, "w", encoding="utf-8") as f:
                    f.write(tex)
                pdf_path = tailor.compile_latex(tex_path, tmpdir)
                self.assertTrue(os.path.isfile(pdf_path))


if __name__ == "__main__":
    unittest.main()
