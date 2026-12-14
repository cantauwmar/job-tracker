import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import database as db
import main

EXAMPLE_PROFILE_PATH = PROJECT_ROOT / "harness" / "profile.example.json"

R3_FIELDS = [
    "salutation",
    "gender",
    "country",
    "citizenship",
    "place_of_birth",
    "work_authorization",
    "us_person_itar",
    "willing_to_relocate",
    "linkedin_url",
    "expected_graduation",
    "weekly_hours_num",
    "university",
    "degree",
    "semester",
]

EXISTING_PROFILE_FIELDS = [
    "name",
    "first_name",
    "last_name",
    "apply_email",
    "email",
    "phone",
    "street",
    "zip",
    "city",
    "portfolio_url",
    "github_url",
    "availability",
]


class TestApplyKitAPI(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmpdir.name)
        self.db_path = self.tmp_path / "test_applications.db"
        self.active_file = self.tmp_path / ".active_apply.json"
        self.output_dir = self.tmp_path / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.master_dir = self.tmp_path / "master_templates"
        self.master_dir.mkdir(parents=True, exist_ok=True)

        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )
        self.TestingSessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        db.Base.metadata.create_all(bind=self.engine)

        with open(EXAMPLE_PROFILE_PATH, "r", encoding="utf-8") as f:
            self.example_profile = json.load(f)

        def override_get_db():
            session = self.TestingSessionLocal()
            try:
                yield session
            finally:
                session.close()

        main.app.dependency_overrides[db.get_db] = override_get_db

        self.patches = [
            patch.object(main, "ACTIVE_APPLY_FILE", str(self.active_file)),
            patch.object(main, "OUTPUT_DIR", str(self.output_dir)),
            patch.object(main, "load_profile", lambda: dict(self.example_profile)),
            patch.object(main, "find_application_pdfs", lambda app_id: (None, None)),
            patch.object(main, "load_cover_letter_text", lambda app_id: ""),
            patch.dict(os.environ, {"BEWERBUNG_DIR": str(self.tmp_path)}),
        ]
        for p in self.patches:
            p.start()

        self.client = TestClient(main.app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        main.app.dependency_overrides.clear()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def _create_app(
        self,
        company: str,
        position: str = "Werkstudent Softwareentwicklung",
        status: db.ApplicationStatus = db.ApplicationStatus.DRAFT,
        job_url: str = "https://example.org/jobs/1",
        hourly_wage: float | None = 19.5,
        notes: str | None = "Testnotiz",
    ) -> int:
        session = self.TestingSessionLocal()
        try:
            app_obj = db.Application(
                company=company,
                position=position,
                job_type=db.JobType.IT_STUDENT,
                status=status,
                job_url=job_url,
                hourly_wage=hourly_wage,
                notes=notes,
            )
            session.add(app_obj)
            session.commit()
            session.refresh(app_obj)
            return app_obj.id
        finally:
            session.close()

    def test_get_applications_ordered_newest_first_and_fields(self):
        id1 = self._create_app("Alpha GmbH", job_url="https://example.org/1")
        id2 = self._create_app("Beta AG", job_url="https://example.org/2")
        id3 = self._create_app("Gamma SE", job_url="https://example.org/3")

        resp = self.client.get("/api/applications")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual([item["id"] for item in data], [id3, id2, id1])
        for item in data:
            for key in ("id", "company", "position", "status", "job_url", "hourly_wage", "notes"):
                self.assertIn(key, item)

    def test_active_apply_kit_normal_missing_stale_corrupt_and_empty_db(self):
        # Empty DB -> 404
        resp_empty = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_empty.status_code, 404)

        id1 = self._create_app("First Corp")
        id2 = self._create_app("Second Corp")

        # Missing .active_apply.json -> falls back to newest (id2)
        resp_missing = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_missing.status_code, 200)
        self.assertEqual(resp_missing.json()["app_id"], id2)

        # Valid .active_apply.json pointing to id1
        self.active_file.write_text(json.dumps({"app_id": id1}), encoding="utf-8")
        resp_active = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_active.status_code, 200)
        self.assertEqual(resp_active.json()["app_id"], id1)
        self.assertEqual(resp_active.json()["company"], "First Corp")

        # Stale deleted app_id -> falls back to newest (id2) instead of 404
        self.active_file.write_text(json.dumps({"app_id": 999999}), encoding="utf-8")
        resp_stale = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_stale.status_code, 200)
        self.assertEqual(resp_stale.json()["app_id"], id2)
        self.assertEqual(resp_stale.json()["company"], "Second Corp")

        # Corrupt .active_apply.json -> falls back to newest (id2)
        self.active_file.write_text("{not-valid-json", encoding="utf-8")
        resp_corrupt = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_corrupt.status_code, 200)
        self.assertEqual(resp_corrupt.json()["app_id"], id2)

    def test_get_apply_kit_by_id_valid_and_404(self):
        id1 = self._create_app("Join Tech GmbH", position="Working Student Backend")
        id2 = self._create_app("Other Corp")
        self.active_file.write_text(json.dumps({"app_id": id2}), encoding="utf-8")

        resp = self.client.get(f"/api/apply-kit/{id1}")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["app_id"], id1)
        self.assertEqual(body["company"], "Join Tech GmbH")
        self.assertEqual(body["position"], "Working Student Backend")

        resp_404 = self.client.get("/api/apply-kit/999999")
        self.assertEqual(resp_404.status_code, 404)

    def test_select_active_apply_kit_updates_active_and_404(self):
        id1 = self._create_app("Select Me GmbH")
        id2 = self._create_app("Latest Corp")

        resp = self.client.post(f"/api/apply-kit/select/{id1}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["app_id"], id1)
        self.assertEqual(resp.json()["company"], "Select Me GmbH")

        saved = json.loads(self.active_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["app_id"], id1)

        resp_active = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp_active.status_code, 200)
        self.assertEqual(resp_active.json()["app_id"], id1)

        resp_404 = self.client.post("/api/apply-kit/select/888888")
        self.assertEqual(resp_404.status_code, 404)
        # Active file remains unchanged
        saved_after = json.loads(self.active_file.read_text(encoding="utf-8"))
        self.assertEqual(saved_after["app_id"], id1)

    def test_apply_kit_exposes_all_14_r3_and_existing_profile_fields(self):
        id1 = self._create_app("Fields Corp")
        resp = self.client.get(f"/api/apply-kit/{id1}")
        self.assertEqual(resp.status_code, 200)
        profile = resp.json()["profile"]

        for field in EXISTING_PROFILE_FIELDS + R3_FIELDS:
            self.assertIn(field, profile, f"Missing profile field: {field}")
            self.assertEqual(
                profile[field],
                self.example_profile[field],
                f"Mismatch on profile field: {field}",
            )

    def test_apply_kit_email_fallback(self):
        id1 = self._create_app("Email Fallback Corp")

        only_email = dict(self.example_profile)
        only_email.pop("apply_email", None)
        only_email["email"] = "fallback@example.com"
        with patch.object(main, "load_profile", lambda: only_email):
            resp = self.client.get(f"/api/apply-kit/{id1}")
            self.assertEqual(resp.status_code, 200)
            p = resp.json()["profile"]
            self.assertEqual(p["apply_email"], "fallback@example.com")
            self.assertEqual(p["email"], "fallback@example.com")

        only_apply = dict(self.example_profile)
        only_apply.pop("email", None)
        only_apply["apply_email"] = "apply-only@example.com"
        with patch.object(main, "load_profile", lambda: only_apply):
            resp2 = self.client.get(f"/api/apply-kit/{id1}")
            self.assertEqual(resp2.status_code, 200)
            p2 = resp2.json()["profile"]
            self.assertEqual(p2["apply_email"], "apply-only@example.com")
            self.assertEqual(p2["email"], "apply-only@example.com")

    def test_get_master_pdf_dynamic_globbing(self):
        # Missing files -> 404
        self.assertEqual(self.client.get("/api/apply-kit/master/cv").status_code, 404)
        self.assertEqual(self.client.get("/api/apply-kit/master/cover").status_code, 404)

        # Primary patterns: cv_*.pdf and anschreiben_*.pdf
        cv_file = self.master_dir / "cv_max_mustermann_master.pdf"
        cover_file = self.master_dir / "anschreiben_max_mustermann_master.pdf"
        cv_file.write_bytes(b"%PDF-1.4\n%cv\n")
        cover_file.write_bytes(b"%PDF-1.4\n%cover\n")

        r_cv = self.client.get("/api/apply-kit/master/cv")
        self.assertEqual(r_cv.status_code, 200)
        self.assertEqual(r_cv.headers["content-type"], "application/pdf")
        self.assertIn("cv_max_mustermann_master.pdf", r_cv.headers.get("content-disposition", ""))

        r_cov = self.client.get("/api/apply-kit/master/cover")
        self.assertEqual(r_cov.status_code, 200)
        self.assertEqual(r_cov.headers["content-type"], "application/pdf")
        self.assertIn("anschreiben_max_mustermann_master.pdf", r_cov.headers.get("content-disposition", ""))

        # Fallback patterns: *cv*.pdf and *anschreiben*.pdf
        cv_file.unlink()
        cover_file.unlink()
        fb_cv = self.master_dir / "custom_cv_2026.pdf"
        fb_cov = self.master_dir / "custom_anschreiben_2026.pdf"
        fb_cv.write_bytes(b"%PDF-1.4\n%fb-cv\n")
        fb_cov.write_bytes(b"%PDF-1.4\n%fb-cover\n")

        r_fb_cv = self.client.get("/api/apply-kit/master/cv")
        self.assertEqual(r_fb_cv.status_code, 200)
        self.assertIn("custom_cv_2026.pdf", r_fb_cv.headers.get("content-disposition", ""))

        r_fb_cov = self.client.get("/api/apply-kit/master/cover")
        self.assertEqual(r_fb_cov.status_code, 200)
        self.assertIn("custom_anschreiben_2026.pdf", r_fb_cov.headers.get("content-disposition", ""))

        # Invalid doc_type -> 404
        self.assertEqual(self.client.get("/api/apply-kit/master/unknown").status_code, 404)

    def test_tailor_renders_tex_with_example_profile(self):
        from harness import tailor

        sample = tailor.TailoredApplication(
            recipient_company="Example Tech GmbH",
            recipient_contact="Hiring Team",
            recipient_city_line="Berlin",
            subject="Bewerbung als Werkstudent",
            salutation="Sehr geehrte Damen und Herren,",
            paragraph_1_hook="als Informatik-Student...",
            paragraph_2_tech="Python und FastAPI...",
            paragraph_3_experience="Praktische Erfahrung...",
            paragraph_4_closing="Ich freue mich auf ein Gespräch.",
            project_order=["job-tracker"],
            cv_focus_line="Backend, REST-APIs",
            research_summary="Tech-Fokus.",
        )
        with patch.object(tailor, "load_profile", lambda: dict(self.example_profile)), \
             patch.object(tailor, "PROFILE", dict(self.example_profile)):
            cover_tex = tailor.render_cover_letter_tex(sample)
            cv_tex = tailor.render_cv_tex(sample)

        self.assertIn("Max Mustermann", cover_tex)
        self.assertIn("Musterstraße 1", cover_tex)
        self.assertIn("Max Mustermann", cv_tex)
        self.assertIn("Technische Universität Berlin", cv_tex)
        self.assertIn("Python, C", cv_tex)

    def test_scout_evaluate_job_uses_loaded_profile_in_prompt(self):
        from types import SimpleNamespace
        from harness import scout

        captured_prompts = []

        def fake_generate_content(**kwargs):
            captured_prompts.append(kwargs["contents"])
            return SimpleNamespace(
                text=json.dumps({
                    "is_match": True,
                    "company": "Example Corp",
                    "position": "Werkstudent IT",
                    "job_type": "IT-Werkstudent",
                    "hourly_wage": 18.0,
                    "estimated_wage": None,
                    "hours_per_week": "16",
                    "location": "Berlin",
                    "reason": "Passend",
                })
            )

        from unittest.mock import MagicMock

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = fake_generate_content

        with patch.object(scout, "load_profile", lambda: dict(self.example_profile)), \
             patch.object(scout, "client", mock_client):
            ev = scout.evaluate_job("Werkstudent Informatik Berlin Python")

        self.assertIsNotNone(ev)
        self.assertTrue(ev.is_match)
        self.assertEqual(len(captured_prompts), 1)
        # PII-Schutz: Vorname darf nicht im Klartext im LLM-Prompt landen
        self.assertNotIn("Max", captured_prompts[0])
        self.assertIn("[KANDIDAT_VORNAME]", captured_prompts[0])
        self.assertIn("B.Sc. Informatik", captured_prompts[0])
        self.assertIn("Technische Universität Berlin", captured_prompts[0])

    def test_scout_import_without_gemini_api_key_and_lazy_error(self):
        import subprocess
        from unittest.mock import MagicMock
        from harness import scout

        env = dict(os.environ)
        env["GEMINI_API_KEY"] = ""
        proc = subprocess.run(
            [sys.executable, "-c", "import harness.scout as s; assert s.client is None"],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"Import failed without GEMINI_API_KEY: {proc.stderr}")

        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), \
             patch.object(scout, "client", None):
            with self.assertRaises(ValueError):
                scout.evaluate_job("Werkstudent Informatik Berlin")

            mock_client = MagicMock()
            mock_client.models.generate_content.return_value = MagicMock(
                text=json.dumps({
                    "is_match": False,
                    "company": "TestCo",
                    "position": "Role",
                    "job_type": "Sonstige",
                    "hourly_wage": None,
                    "estimated_wage": None,
                    "hours_per_week": None,
                    "location": "Berlin",
                    "reason": "No match",
                })
            )
            with patch("harness.scout.client", mock_client), \
                 patch.object(scout, "load_profile", lambda: dict(self.example_profile)):
                res = scout.evaluate_job("Some job")
            self.assertIsNotNone(res)
            self.assertFalse(res.is_match)

    def test_get_active_apply_id_rejects_boolean(self):
        id1 = self._create_app("First Corp")
        id2 = self._create_app("Second Corp")
        self.active_file.write_text(json.dumps({"app_id": True}), encoding="utf-8")

        self.assertIsNone(main.get_active_apply_id())
        resp = self.client.get("/api/apply-kit/active")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["app_id"], id2)
        self.assertNotEqual(id1, id2)

    def test_transcript_endpoint_rejects_directories_and_outside_paths(self):
        id1 = self._create_app("Transcript Corp")
        valid_pdf = self.tmp_path / "docs" / "transcript.pdf"
        valid_pdf.parent.mkdir(parents=True, exist_ok=True)
        valid_pdf.write_bytes(b"%PDF-1.4\n%transcript\n")

        for bad_rel in (".", "docs", "/etc/hostname", "../outside.pdf"):
            bad_prof = dict(self.example_profile, transcript_pdf=bad_rel)
            with patch.object(main, "load_profile", lambda p=bad_prof: p):
                self.assertEqual(self.client.get("/api/apply-kit/transcript").status_code, 404)
                kit_resp = self.client.get(f"/api/apply-kit/{id1}")
                self.assertEqual(kit_resp.status_code, 200)
                self.assertIsNone(kit_resp.json()["transcript_url"])

        good_prof = dict(self.example_profile, transcript_pdf="docs/transcript.pdf")
        with patch.object(main, "load_profile", lambda: good_prof):
            ok_resp = self.client.get("/api/apply-kit/transcript")
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(ok_resp.headers["content-type"], "application/pdf")

    def test_apply_kit_payload_output_dir_commonpath_no_prefix_collision(self):
        id1 = self._create_app("Prefix Collision Corp")
        out_dir = self.tmp_path / "out"
        out_master_dir = self.tmp_path / "out_master"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_master_dir.mkdir(parents=True, exist_ok=True)
        master_cv = out_master_dir / "cv_test.pdf"
        master_cv.write_bytes(b"%PDF-1.4\n%master\n")

        with patch.object(main, "OUTPUT_DIR", str(out_dir)), \
             patch.object(main, "find_application_pdfs", lambda _id: (str(master_cv), None)):
            resp = self.client.get(f"/api/apply-kit/{id1}")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["has_tailored_pdfs"])
        self.assertEqual(body["cv_url"], "/api/apply-kit/master/cv")

    def test_tailor_endpoint_404_does_not_overwrite_active_apply_id(self):
        id1 = self._create_app("Existing Corp")
        self.active_file.write_text(json.dumps({"app_id": id1}), encoding="utf-8")

        resp = self.client.post("/api/applications/999999/tailor", json={"web_search": False})
        self.assertEqual(resp.status_code, 404)
        saved = json.loads(self.active_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["app_id"], id1)

    def test_apply_copilot_and_tailor_load_profile_corrupt_json_and_pdf_glob(self):
        from harness import apply_copilot, tailor

        corrupt_dir = self.tmp_path / "corrupt_harness"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        (corrupt_dir / "profile.json").write_text("{corrupt", encoding="utf-8")

        with patch.object(apply_copilot, "BASE_DIR", str(corrupt_dir)):
            self.assertEqual(apply_copilot.load_profile(), {})
        with patch.object(tailor, "BASE_DIR", str(corrupt_dir)):
            self.assertEqual(tailor.load_profile(), {})

        master_dir = self.tmp_path / "copilot_master"
        master_dir.mkdir(parents=True, exist_ok=True)
        custom_cv = master_dir / "My_CV_2026.pdf"
        custom_cl = master_dir / "Custom_Anschreiben.pdf"
        custom_cv.write_bytes(b"%PDF-1.4\n%cv\n")
        custom_cl.write_bytes(b"%PDF-1.4\n%cl\n")

        with patch.object(apply_copilot, "OUTPUT_BASE_DIR", str(self.tmp_path / "empty_out")), \
             patch.object(apply_copilot, "MASTER_DIR", str(master_dir)):
            cv_pdf, cover_pdf = apply_copilot.find_application_pdfs(999)

        self.assertEqual(cv_pdf, str(custom_cv))
        self.assertEqual(cover_pdf, str(custom_cl))

    def test_settings_document_upload_valid_and_invalid(self):
        uploads_dir = self.tmp_path / "uploads"
        profile_file = self.tmp_path / "profile.json"
        profile_file.write_text(json.dumps(self.example_profile), encoding="utf-8")

        with patch.object(main, "UPLOADS_DIR", str(uploads_dir)), \
             patch.object(main, "get_profile_path", lambda: str(profile_file)):
            r_cv = self.client.post(
                "/api/settings/upload/cv",
                files={"file": ("my_cv.pdf", b"%PDF-1.4\n%test-cv\n", "application/pdf")},
            )
            self.assertEqual(r_cv.status_code, 200)
            self.assertEqual(r_cv.json()["cv_mode"], "hybrid")
            saved_prof = json.loads(profile_file.read_text(encoding="utf-8"))
            self.assertTrue((uploads_dir / saved_prof["custom_cv_pdf"]).is_file())

            r_photo = self.client.post(
                "/api/settings/upload/photo",
                files={"file": ("pic.png", b"\x89PNG\r\n\x1a\n", "image/png")},
            )
            self.assertEqual(r_photo.status_code, 200)
            self.assertEqual(r_photo.json()["path"], "bewerbungsfoto.png")

            r_bad = self.client.post(
                "/api/settings/upload/cv",
                files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
            )
            self.assertEqual(r_bad.status_code, 400)

    def test_tailor_hybrid_without_pdflatex_and_photoless_latex(self):
        from harness import tailor

        sample = tailor.TailoredApplication(
            recipient_company="Berlin Tech GmbH",
            recipient_contact="Hiring Team",
            recipient_city_line="Berlin",
            subject="Bewerbung als Werkstudent",
            salutation="Sehr geehrte Damen und Herren,",
            paragraph_1_hook="als Informatik-Student...",
            paragraph_2_tech="Python und FastAPI...",
            paragraph_3_experience="Praktische Erfahrung...",
            paragraph_4_closing="Ich freue mich auf ein Gespräch.",
            project_order=["job-tracker"],
            cv_focus_line="Backend, REST-APIs",
            research_summary="Tech-Fokus.",
        )
        with patch.object(tailor, "load_profile", lambda: dict(self.example_profile)), \
             patch.object(tailor, "PROFILE", dict(self.example_profile)):
            cv_tex_nophoto = tailor.render_cv_tex(sample, photo_filename=None)
            self.assertNotIn(r"\includegraphics", cv_tex_nophoto)
            cv_tex_photo = tailor.render_cv_tex(sample, photo_filename="bewerbungsfoto.png")
            self.assertIn(r"\includegraphics", cv_tex_photo)
            self.assertIn("bewerbungsfoto.png", cv_tex_photo)

        uploads_dir = self.tmp_path / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        (uploads_dir / "cv_user.pdf").write_bytes(b"%PDF-1.4\n%user-cv\n")
        hybrid_prof = dict(self.example_profile, cv_mode="hybrid", custom_cv_pdf="cv_user.pdf")
        app_id = self._create_app("Hybrid Corp")

        with patch.object(tailor, "load_profile", lambda: hybrid_prof), \
             patch.object(tailor, "fetch_application_from_db", lambda _id: {"id": app_id, "company": "Hybrid Corp", "position": "Werkstudent", "job_url": ""}), \
             patch.object(tailor, "fetch_job_text", lambda _u: "Python"), \
             patch.object(tailor, "generate_tailored_content", lambda **kw: sample), \
             patch.object(tailor, "_get_dirs", lambda: (str(self.tmp_path), str(self.master_dir), str(self.output_dir))), \
             patch.object(tailor, "get_uploads_dir", lambda: str(uploads_dir)), \
             patch("shutil.which", return_value=None):
            res = tailor.tailor_application(app_id, web_search=False)

        self.assertEqual(res["mode"], "hybrid")
        self.assertTrue(res["pdflatex_missing"])
        self.assertTrue(res["cover_letter_url"].endswith(".pdf"))
        self.assertTrue(os.path.isfile(res["cover_letter_pdf"]))
        self.assertTrue(os.path.isfile(res["cv_pdf"]))

    def test_open_folder_and_mail_draft_headless_fallback(self):
        app_id = self._create_app("Headless Corp", job_url="mailto:jobs@example.com")
        app_dir = self.output_dir / f"{app_id}_Headless_Corp"
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "Max_Mustermann_CV_Headless_Corp.pdf").write_bytes(b"%PDF-1.4\n")

        with patch.object(main, "is_docker_or_headless", return_value=True):
            r_folder = self.client.post(f"/api/applications/{app_id}/open-folder")
            self.assertEqual(r_folder.status_code, 200)
            body = r_folder.json()
            self.assertFalse(body["opened"])
            self.assertEqual(len(body["files"]), 1)
            self.assertTrue(body["files"][0]["url"].startswith("/output/"))

            r_mail = self.client.post(f"/api/applications/{app_id}/mail-draft", json={"to": "jobs@example.com"})
            self.assertEqual(r_mail.status_code, 200)
            self.assertFalse(r_mail.json()["window_launched"])
            self.assertTrue(r_mail.json()["mailto_url"].startswith("mailto:jobs%40example.com"))

    def test_salary_parsing_handles_german_thousands_annual_monthly_and_hourly(self):
        cases = [
            ("Gehalt: 50.500 € p.a.", "50500", "50.500 €", None),
            ("Gehalt: 50.000,- € p.a.", "50000", "50.000 €", None),
            ("Vergütung: 45.000 - 55.000 € / Jahr", "50000", "50.000 €", None),
            ("Gehalt: 3.200 € / Monat", "38400", "38.400 €", None),
            ("Gehalt: 52.000 €", "52000", "52.000 €", None),
            ("Vergütung: 18,50 €/h", None, None, "18.50 €/h"),
            ("Vergütung: 18 - 22 €", None, None, "21.50 €/h"),
        ]
        for idx, (notes, exp_annual_num, exp_annual_text, exp_wage_text) in enumerate(cases, 1):
            with self.subTest(notes=notes):
                app_id = self._create_app(f"SalaryCo {idx}", hourly_wage=None, notes=notes)
                resp = self.client.get(f"/api/apply-kit/{app_id}")
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                if exp_annual_num is not None:
                    self.assertEqual(body["expected_annual_wage_num"], exp_annual_num)
                    self.assertEqual(body["expected_annual_wage_text"], exp_annual_text)
                    self.assertNotEqual(body["expected_wage_text"], "50 €/h")
                if exp_wage_text is not None:
                    self.assertEqual(body["expected_wage_text"], exp_wage_text)

    def test_save_env_settings_allows_imap_folder(self):
        env_file = self.tmp_path / ".env"
        with patch.object(main, "get_env_path", lambda: str(env_file)), \
             patch.dict(os.environ, {}, clear=False):
            resp = self.client.post("/api/settings/env", json={"IMAP_FOLDER": "Bewerbungen"})
            self.assertEqual(resp.status_code, 200)
            self.assertIn('IMAP_FOLDER="Bewerbungen"', env_file.read_text(encoding="utf-8"))
            self.assertEqual(os.environ.get("IMAP_FOLDER"), "Bewerbungen")

    def test_auto_configure_preserves_min_wage_and_forbidden_fields(self):
        sources_file = self.tmp_path / "sources_config.json"
        sources_file.write_text(json.dumps({
            "settings": {"min_hourly_wage": 15.0, "location": "Berlin", "target_roles": "Alt", "forbidden_fields": "Alt"},
            "platforms": [],
        }), encoding="utf-8")

        with patch.object(main, "get_sources_path", lambda: str(sources_file)), \
             patch("harness.portal_discovery.discover_portals_with_gemini", return_value=[{"id": "stepstone", "name": "StepStone", "enabled": True}]):
            resp = self.client.post("/api/settings/scout/auto-configure", json={
                "target_roles": "Pflegefachkraft",
                "location": "Hamburg",
                "min_hourly_wage": 21.5,
                "forbidden_fields": "Zeitarbeit, Callcenter",
            })
        self.assertEqual(resp.status_code, 200)
        saved = json.loads(sources_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["settings"]["min_hourly_wage"], 21.5)
        self.assertEqual(saved["settings"]["forbidden_fields"], "Zeitarbeit, Callcenter")
        self.assertEqual(saved["settings"]["target_roles"], "Pflegefachkraft")
        self.assertEqual(saved["settings"]["location"], "Hamburg")

    def test_settings_page_has_neutral_labels_and_missing_profile_fields(self):
        resp = self.client.get("/settings")
        self.assertEqual(resp.status_code, 200)
        html = resp.text
        self.assertIn("Abschluss / Qualifikation", html)
        self.assertIn("Zeugnis / Nachweis (PDF, optional)", html)
        for field_id in ("p_dob", "p_place_of_birth", "p_zip_city", "p_address"):
            self.assertIn(field_id, html)


if __name__ == "__main__":
    unittest.main()

