"""Unit-Tests für den branchenübergreifenden Master-CV Builder (Presets, DOCX/PDF, PII-Import, LaTeX & HTML)."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from harness.cv_builder import (
    CV_PRESETS,
    extract_cv_text_from_bytes,
    import_cv_with_llm,
    render_master_cv_html,
)
from harness.tailor import render_cv_tex


def _make_minimal_docx(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body_xml = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


class TestCvBuilder(unittest.TestCase):
    def test_five_industry_presets_present_and_complete(self):
        expected = {"general", "care_social", "trades_logistics", "it_engineering", "creative_marketing"}
        self.assertEqual(set(CV_PRESETS.keys()), expected)
        for key, preset in CV_PRESETS.items():
            self.assertIn("headings", preset, key)
            self.assertIn("skill_labels", preset, key)
            self.assertIn("placeholders", preset, key)

    def test_extract_docx_text_without_external_deps(self):
        docx_bytes = _make_minimal_docx([
            "Lebenslauf Erika Musterfrau",
            "Pflegefachkraft bei Klinikum Nord (2019 - heute)",
            "Fortbildung Wundmanagement (2023)",
        ])
        text = extract_cv_text_from_bytes("cv.docx", docx_bytes)
        self.assertIn("Pflegefachkraft bei Klinikum Nord", text)
        self.assertIn("Fortbildung Wundmanagement", text)

    def test_import_cv_with_llm_scrubs_pii_and_unscrubs_result(self):
        docx_bytes = _make_minimal_docx([
            "Erika Musterfrau, Beispielweg 9, erika@example.org",
            "Sachbearbeiterin bei Verwaltung Berlin (2020 - heute)",
            "MS Office, SAP, Kundenbetreuung",
        ])
        captured_prompts = []

        fake_resp = MagicMock()
        fake_resp.text = json.dumps({
            "cv_preset": "general",
            "summary": "Erfahrene Sachbearbeiterin für [KANDIDAT_NAME].",
            "experience": [{
                "role": "Sachbearbeiterin",
                "organization": "Verwaltung Berlin",
                "period": "2020 - heute",
                "location": "Berlin",
                "bullets": ["Kundenbetreuung und Terminplanung"],
            }],
            "education": [],
            "projects": [],
            "certificates": [],
            "skills_languages": "Kundenbetreuung, Sachbearbeitung",
            "skills_tools": "MS Office, SAP",
            "languages": "Deutsch (Muttersprache)",
            "drivers_license": "Klasse B",
        })

        fake_client = MagicMock()
        def _gen(**kwargs):
            captured_prompts.append(kwargs.get("contents", ""))
            return fake_resp
        fake_client.models.generate_content.side_effect = _gen

        with patch("google.genai.Client", return_value=fake_client):
            result = import_cv_with_llm(
                "lebenslauf.docx",
                docx_bytes,
                current_profile={"name": "Erika Musterfrau", "email": "erika@example.org", "street": "Beispielweg 9"},
                api_key="fake-key",
            )

        self.assertEqual(len(captured_prompts), 1)
        self.assertNotIn("Erika Musterfrau", captured_prompts[0])
        self.assertNotIn("erika@example.org", captured_prompts[0])
        self.assertIn("[KANDIDAT_NAME]", captured_prompts[0])
        self.assertEqual(result["cv_preset"], "general")
        self.assertIn("Erika Musterfrau", result["summary"])
        self.assertEqual(result["experience"][0]["role"], "Sachbearbeiterin")

    def test_render_cv_tex_and_html_omit_empty_sections_for_non_it(self):
        profile = {
            "name": "Erika Musterfrau",
            "email": "erika@example.org",
            "city": "Berlin",
            "cv_preset": "care_social",
            "summary": "Empathische Pflegefachkraft mit Schwerpunkt ambulante Versorgung.",
            "drivers_license": "Führerschein Klasse B",
            "experience": [{
                "role": "Pflegefachkraft",
                "organization": "Diakonie Berlin",
                "period": "2020 – heute",
                "location": "Berlin",
                "bullets": ["Grund- und Behandlungspflege", "Digitale Pflegedokumentation"],
            }],
            "education": [{
                "title": "Examen Gesundheits- und Krankenpflege",
                "institution": "Pflegeschule Berlin",
                "period": "2017 – 2020",
                "details": "",
            }],
            "projects": [],
            "certificates": [{"title": "Wundexpertin ICW", "issuer": "ICW", "year": "2023"}],
            "skills_languages": "Grundpflege, Wundversorgung",
            "skills_tools": "Medifox, Vivendi",
            "languages": "Deutsch (Muttersprache)",
        }

        tex = render_cv_tex(data=None, photo_filename=None, profile_override=profile)
        self.assertIn("Berufliche Praxis", tex)
        self.assertIn("Wundexpertin ICW", tex)
        self.assertIn("Führerschein Klasse B", tex)
        # Keine IT-Altlasten im Pflege-CV
        self.assertNotIn("Software-", tex)
        self.assertNotIn("Programmiersprachen", tex)
        self.assertNotIn("GitHub:", tex)

        html_out = render_master_cv_html(profile)
        self.assertIn("Berufliche Praxis &amp; Stationen", html_out)
        self.assertIn("Wundexpertin ICW", html_out)
        self.assertNotIn("Ehrenamt &amp; Besondere Projekte", html_out)

    def test_api_cv_presets_and_html_preview(self):
        import main
        client = TestClient(main.app)

        r_presets = client.get("/api/cv/presets")
        self.assertEqual(r_presets.status_code, 200)
        self.assertIn("care_social", r_presets.json()["presets"])

        r_prev = client.post("/api/cv/preview", json={
            "mode": "html",
            "profile": {
                "name": "Test Person",
                "cv_preset": "trades_logistics",
                "summary": "Erfahrener Fachlagerist",
                "drivers_license": "Staplerschein",
                "experience": [{"role": "Fachlagerist", "organization": "Nord Logistik", "period": "2021–2026", "location": "Berlin", "bullets": ["Kommissionierung"]}],
            },
        })
        self.assertEqual(r_prev.status_code, 200)
        self.assertEqual(r_prev.json()["mode"], "html")

        r_html = client.get("/cv/preview")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("Fachlagerist", r_html.text)
        self.assertIn("Staplerschein", r_html.text)

    def test_portal_discovery_fallback_and_gemini_priority_limits(self):
        from harness.portal_discovery import build_fallback_platforms, discover_portals_with_gemini

        fb = build_fallback_platforms("Pflegefachkraft", "München")
        self.assertGreaterEqual(len(fb), 3)
        fb_student = build_fallback_platforms("Werkstudent Informatik", "Berlin")
        self.assertGreaterEqual(len(fb_student), 5)
        step = next(p for p in fb if p["type"] == "stepstone")
        self.assertIn("in-muenchen", step["search_url"])
        self.assertEqual(step["max_items"], 100)

        fake_resp = MagicMock()
        fake_resp.text = json.dumps({
            "platforms": [
                {"platform_family": "stepstone", "role_query": "Pflegefachkraft", "priority": 1, "reason": "Top Pflege-Abdeckung"},
                {"platform_family": "xing", "role_query": "Pflegefachkraft", "priority": 2, "reason": "DACH Netzwerk"},
                {"platform_family": "arbeitnow", "role_query": "Pflegefachkraft", "priority": 3, "reason": "API"},
                {"platform_family": "studentjob", "role_query": "Pflegehelfer", "priority": 3, "reason": "Teilzeit"},
            ]
        })
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = fake_resp
        with patch("google.genai.Client", return_value=fake_client):
            res = discover_portals_with_gemini("Pflegefachkraft", "Hamburg", api_key="fake-key")
        self.assertGreaterEqual(len(res), 4)
        self.assertEqual(res[0]["max_items"], 100)
        self.assertEqual(res[1]["max_items"], 50)
        self.assertEqual(res[2]["max_items"], 30)
        self.assertIn("in-hamburg", res[0]["search_url"])

    def test_updater_protects_user_data_and_checks_paths(self):
        from harness.updater import _is_updatable_path

        self.assertTrue(_is_updatable_path("main.py"))
        self.assertTrue(_is_updatable_path("harness/scout.py"))
        self.assertTrue(_is_updatable_path("templates/index.html"))
        self.assertTrue(_is_updatable_path("chrome_extension/popup.js"))
        self.assertFalse(_is_updatable_path("applications.db"))
        self.assertFalse(_is_updatable_path(".env"))
        self.assertFalse(_is_updatable_path("harness/profile.json"))
        self.assertFalse(_is_updatable_path("harness/sources_config.json"))
        self.assertFalse(_is_updatable_path("harness/seen_jobs.json"))
        self.assertFalse(_is_updatable_path("uploads/cv.pdf"))
        self.assertFalse(_is_updatable_path("output/1/cover.pdf"))

    def test_sanitize_profile_clears_example_defaults_and_derives_address(self):
        from harness.cv_builder import sanitize_profile

        leaked = {
            "name": "Erika Musterfrau",
            "first_name": "Erika",
            "last_name": "Musterfrau",
            "email": "erika@example.org",
            "street": "Hauptstraße 10",
            "zip": "20095",
            "city": "Hamburg",
            "address": "Musterstraße 1, 10115 Berlin",
            "zip_city": "10115 Berlin",
            "study_focus": "Datensysteme, Systemprogrammierung, Relationale Datenbanken, Algorithmen & Datenstrukturen",
            "prior_education": "B.Sc. Informatik an der Universität Potsdam (10/2023–09/2024)",
            "school": "Abitur (Note 2,0)",
            "school_details": "Leistungskurs Informatik",
            "internship": "Praktikant im IT-Bereich (Prozessmanagement, Systemdokumentation)",
        }
        cleaned = sanitize_profile(leaked)
        self.assertEqual(cleaned["zip_city"], "20095 Hamburg")
        self.assertEqual(cleaned["address"], "Hauptstraße 10, 20095 Hamburg")
        for f in ("study_focus", "prior_education", "school", "school_details", "internship"):
            self.assertEqual(cleaned[f], "", f"{f} should be cleared")

        # Unchanged Max Mustermann keeps template defaults
        tmpl = {
            "name": "Max Mustermann",
            "first_name": "Max",
            "last_name": "Mustermann",
            "email": "max.mustermann@example.com",
            "street": "Musterstraße 1",
            "zip": "10115",
            "city": "Berlin",
            "address": "Musterstraße 1, 10115 Berlin",
            "zip_city": "10115 Berlin",
            "study_focus": "Datensysteme, Systemprogrammierung, Relationale Datenbanken, Algorithmen & Datenstrukturen",
        }
        kept = sanitize_profile(tmpl)
        self.assertEqual(kept["zip_city"], "10115 Berlin")
        self.assertIn("Datensysteme", kept["study_focus"])

    def test_skill_discovery_ignores_leaked_example_fields_and_scrubs_pii(self):
        from harness.skill_discovery import InitialSkillDiscovery, discover_skills_from_profile_and_cv

        captured = []

        def fake_gen_json(prompt, schema, **kwargs):
            captured.append(prompt)
            return InitialSkillDiscovery(candidate_skills=["Pflegeplanung"], domain_catalog=[])

        prof = {
            "name": "Erika Musterfrau",
            "email": "erika@example.org",
            "degree": "Examen Pflegefachkraft",
            "study_focus": "Datensysteme, Systemprogrammierung, Relationale Datenbanken, Algorithmen & Datenstrukturen",
            "internship": "Praktikant im IT-Bereich (Prozessmanagement, Systemdokumentation)",
            "skills_languages": "Grundpflege, Wundversorgung",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch("harness.skill_discovery.has_llm_configured", return_value=True), \
                 patch("harness.skill_discovery.generate_json", side_effect=fake_gen_json), \
                 patch("harness.skill_discovery.get_skills_catalog_path", return_value=os.path.join(tmpdir, "skills.json")):
                res = discover_skills_from_profile_and_cv(
                    profile=prof,
                    sources_config={"settings": {"target_roles": "Pflegefachkraft"}},
                    bew_dir=tmpdir,
                )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(captured), 1)
        self.assertNotIn("Datensysteme", captured[0])
        self.assertNotIn("Praktikant im IT-Bereich", captured[0])
        self.assertNotIn("Erika Musterfrau", captured[0])
        self.assertNotIn("erika@example.org", captured[0])

    def test_api_cv_preview_returns_fallback_reason_when_pdflatex_missing_or_fails(self):
        import main
        client = TestClient(main.app)

        with patch("shutil.which", return_value=None):
            r_no_tex = client.post("/api/cv/preview", json={"mode": "auto", "profile": {"name": "Test"}})
        self.assertEqual(r_no_tex.status_code, 200)
        self.assertEqual(r_no_tex.json()["mode"], "html")
        self.assertIn("pdflatex", r_no_tex.json()["fallback_reason"].lower())

        with patch("shutil.which", return_value="/usr/bin/pdflatex"), \
             patch("harness.tailor.compile_latex", side_effect=RuntimeError("Undefined control sequence")):
            r_fail = client.post("/api/cv/preview", json={"mode": "auto", "profile": {"name": "Test"}})
        self.assertEqual(r_fail.status_code, 200)
        self.assertEqual(r_fail.json()["mode"], "html")
        self.assertIn("Undefined control sequence", r_fail.json()["fallback_reason"])

    def test_api_cv_import_maps_transient_503_to_503(self):
        import main
        client = TestClient(main.app)
        docx_bytes = _make_minimal_docx(["Erika Musterfrau", "Pflegefachkraft 2020-2025"])

        with patch("harness.cv_builder.import_cv_with_llm", side_effect=RuntimeError("503 UNAVAILABLE: model overloaded")):
            r = client.post(
                "/api/cv/import",
                files={"file": ("cv.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
        self.assertEqual(r.status_code, 503)
        self.assertIn("503", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
