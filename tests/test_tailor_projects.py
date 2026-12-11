import unittest
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
