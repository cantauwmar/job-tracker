import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfReader

import harness.pdf_fallback as pdf_fallback
import harness.scout as scout
import main


class TestUS3PdfFallbackUS4RouteUS5Scout(unittest.TestCase):
    def test_us3_pure_python_pdf_fallback_generates_readable_a4_pdf(self):
        profile = {
            "name": "Jonas Lindner",
            "degree": "B.A. Marketing",
            "university": "TH Köln",
            "email": "jonas@example.com",
            "zip": "50667",
            "city": "Köln",
            "summary": "Berufseinsteiger im Online-Marketing mit Fokus auf SEO und Analytics.",
            "experience": [
                {"role": "Werkstudent Marketing", "company": "Agentur Beispiel", "period": "2024-2025", "bullets": ["Google Analytics Auswertungen erstellt."]}
            ],
            "skills_languages": "SEO, Google Analytics, Copywriting",
        }
        with tempfile.TemporaryDirectory() as tmp:
            cv_pdf = os.path.join(tmp, "cv.pdf")
            cov_pdf = os.path.join(tmp, "cover.pdf")
            pdf_fallback.render_profile_cv_pdf(profile, cv_pdf)
            pdf_fallback.render_cover_letter_pdf(profile, "Acme GmbH", "Junior Marketing", "Sehr geehrte Damen und Herren,\n\nich bewerbe mich.", cov_pdf)

            self.assertTrue(os.path.getsize(cv_pdf) > 500)
            self.assertTrue(os.path.getsize(cov_pdf) > 500)
            cv_text = "\n".join(p.extract_text() or "" for p in PdfReader(cv_pdf).pages)
            cov_text = "\n".join(p.extract_text() or "" for p in PdfReader(cov_pdf).pages)
            self.assertIn("Jonas Lindner", cv_text)
            self.assertIn("Werkstudent Marketing", cv_text)
            self.assertIn("ACME GMBH", cov_text.upper())

    def test_us4_answer_questions_route_accepts_post_not_405(self):
        client = TestClient(main.app)
        resp = client.post("/api/apply-kit/answer-questions", json={"questions": []})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok", "answers": []})

    def test_us5_save_to_tracker_uses_dynamic_base_and_returns_false_on_error(self):
        ev = scout.JobEvaluation(
            is_match=True,
            company="TestCorp",
            position="Werkstudent IT",
            job_type="IT-Werkstudent",
            hourly_wage=18.0,
            estimated_wage=None,
            hours_per_week="15-20",
            location="Berlin",
            reason="Passt gut.",
        )

        class _ErrResp:
            status_code = 500
            text = "boom"

        with patch.object(scout, "TRACKER_API_BASE", "http://127.0.0.1:8199"), patch.object(
            scout.requests, "post", return_value=_ErrResp()
        ) as m_post:
            ok = scout.save_to_tracker(ev, "https://example.com/job/1", "Python")
            self.assertFalse(ok)
            self.assertEqual(m_post.call_args[0][0], "http://127.0.0.1:8199/api/applications")


if __name__ == "__main__":
    unittest.main()
