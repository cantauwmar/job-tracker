import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import harness.matcher as matcher
import harness.portal_discovery as portal_discovery
import harness.scout as scout
import main


class TestPrio1SecurityAndPrio2Scout(unittest.TestCase):
    def test_us007_get_settings_masks_secrets_and_save_ignores_masked(self):
        client = TestClient(main.app)
        dummy_key = "dummy-key-" + "1234567890"
        dummy_pro = "dummy-pro-" + "0987654321"
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": dummy_key,
                "GEMINI_PRO_API_KEY": dummy_pro,
                "IMAP_PASSWORD": "super-secret-imap-password",
            },
        ):
            r = client.get("/api/settings")
            self.assertEqual(r.status_code, 200)
            env = r.json()["env"]
            self.assertNotIn(dummy_key, env["GEMINI_API_KEY"])
            self.assertNotIn(dummy_pro, env["GEMINI_PRO_API_KEY"])
            self.assertNotIn("super-secret-imap-password", env["IMAP_PASSWORD"])
            self.assertIn("••••", env["GEMINI_API_KEY"])
            self.assertIn("••••", env["IMAP_PASSWORD"])

    def test_us015_non_it_fulltime_classification_portals_and_prefilter(self):
        # Digital Marketing Manager Vollzeit darf NICHT als IT-Werkstudent gespeichert werden
        self.assertEqual(scout.normalize_job_type("Marketing", "Digital Marketing Manager (m/w/d)"), "Sonstige")
        self.assertEqual(scout.normalize_job_type("Pflege", "Exam. Pflegefachkraft Vollzeit"), "Sonstige")
        self.assertEqual(scout.normalize_job_type("IT-Werkstudent", "Werkstudent Python"), "IT-Werkstudent")
        self.assertEqual(scout.normalize_job_type("Werkstudent", "Werkstudent Personal"), "Werkstudent (Non-IT)")

        # Pflege-Vollzeit darf keine Studenten-/Tech-RSS-Portale aufgezwungen bekommen
        plats = portal_discovery.build_fallback_platforms("Pflegefachkraft Vollzeit", "München")
        types = {p["type"] for p in plats}
        ids = {p["id"] for p in plats}
        self.assertNotIn("studentjob", types)
        self.assertNotIn("stellenwerk", types)
        self.assertNotIn("weworkremotely", ids)

        # Bei is_student=False werden Werkstudenten-Stellen vorgefiltert
        passed, reason = matcher.pre_filter_job(
            title="Werkstudent Social Media",
            target_roles="Pflegefachkraft Vollzeit",
            is_student=False,
        )
        self.assertFalse(passed)
        self.assertIn("Vollzeit", reason)

    def test_issue5_generate_keywords_fallback_student_and_non_student(self):
        with patch.object(portal_discovery, "has_llm_configured", return_value=False):
            student_profile = {
                "degree": "B.Sc. Informatik",
                "semester": "5. Fachsemester",
                "skills_languages": "Python, SQL, Java",
                "skills_tools": "Linux, Git",
            }
            res_student = portal_discovery.generate_search_keywords_and_banwords(student_profile)
            self.assertEqual(res_student["source"], "fallback")
            self.assertIn("Werkstudent", res_student["target_roles"])
            self.assertIn("Informatik", res_student["target_roles"])
            self.assertIn("Duales Studium", res_student["forbidden_fields"])
            self.assertIn("Ausbildung", res_student["forbidden_fields"])

            non_student_profile = {
                "is_student": False,
                "degree": "B.Sc. Wirtschaftsinformatik",
                "skills_languages": "Python, SQL",
            }
            res_pro = portal_discovery.generate_search_keywords_and_banwords(non_student_profile)
            self.assertEqual(res_pro["source"], "fallback")
            self.assertNotIn("Werkstudent", res_pro["target_roles"])
            self.assertIn("Werkstudent", res_pro["forbidden_fields"])
            self.assertIn("Wirtschaftsinformatik", res_pro["target_roles"])

            empty_res = portal_discovery.generate_search_keywords_and_banwords({})
            self.assertEqual(empty_res["source"], "fallback")
            self.assertTrue(bool(empty_res["target_roles"]))
            self.assertTrue(bool(empty_res["forbidden_fields"]))

            only_werk_res = portal_discovery.generate_search_keywords_and_banwords(
                {"is_student": "false"},
                current_settings={"target_roles": "Werkstudent Informatik"},
            )
            self.assertTrue(bool(only_werk_res["target_roles"]))
            self.assertNotIn("Werkstudent", only_werk_res["target_roles"])
            self.assertIn("Werkstudent", only_werk_res["forbidden_fields"])

            int_sem_res = portal_discovery.generate_search_keywords_and_banwords(
                {"semester": 5, "projects": [{"title": "Tracker", "tech": "FastAPI, PostgreSQL"}]}
            )
            self.assertIn("Werkstudent", int_sem_res["target_roles"])
            self.assertIn("FastAPI", int_sem_res["target_roles"])
            self.assertIn("Duales Studium", int_sem_res["forbidden_fields"])
            self.assertIn("Ausbildung", int_sem_res["forbidden_fields"])

    def test_issue5_generate_keywords_llm_scrubs_pii_and_enforces_guardrails(self):
        profile = {
            "name": "Erika Beispiel",
            "first_name": "Erika",
            "last_name": "Beispiel",
            "email": "erika.beispiel@example.com",
            "phone": "030 00000000",
            "street": "Musterweg 12",
            "zip": "10115",
            "city": "Berlin",
            "degree": "B.Sc. Informatik",
            "semester": "4. Fachsemester",
            "skills_languages": "Python, C",
            "prompt_bio": "Kontakt: Erika Beispiel, erika.beispiel@example.com, 030 00000000, Musterweg 12, 10115 Berlin.",
        }
        captured = {}

        def fake_generate_json(prompt, schema, **kwargs):
            captured["prompt"] = prompt
            return portal_discovery.SearchKeywordsSchema(
                target_roles="Werkstudent Informatik, Werkstudent Python ([KANDIDAT_NAME])",
                forbidden_fields="Call Center",
            )

        with patch.object(portal_discovery, "has_llm_configured", return_value=True), \
             patch.object(portal_discovery, "generate_json", side_effect=fake_generate_json):
            res = portal_discovery.generate_search_keywords_and_banwords(
                profile, current_settings={"location": "Berlin"}
            )

        self.assertEqual(res["source"], "llm")
        sent_prompt = captured["prompt"]
        self.assertNotIn("Erika Beispiel", sent_prompt)
        self.assertNotIn("erika.beispiel@example.com", sent_prompt)
        self.assertNotIn("030 00000000", sent_prompt)
        self.assertNotIn("Musterweg 12", sent_prompt)
        self.assertNotIn("10115", sent_prompt)
        self.assertIn("[EMAIL]", sent_prompt)
        self.assertIn("Erika Beispiel", res["target_roles"])
        self.assertNotIn("[KANDIDAT_NAME]", res["target_roles"])
        self.assertIn("Duales Studium", res["forbidden_fields"])
        self.assertIn("Ausbildung", res["forbidden_fields"])

    def test_issue5_generate_keywords_endpoint(self):
        client = TestClient(main.app)
        fake_profile = {
            "name": "Erika Beispiel",
            "email": "erika.beispiel@example.com",
            "phone": "030 00000000",
            "degree": "B.Sc. Informatik",
            "semester": "5. Fachsemester",
            "skills_languages": "Python, SQL",
        }
        with patch.object(main, "load_profile", return_value=fake_profile), \
             patch.object(portal_discovery, "has_llm_configured", return_value=False):
            r = client.post(
                "/api/settings/scout/generate-keywords",
                json={"location": "Berlin"},
            )
            r_empty = client.post("/api/settings/scout/generate-keywords")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("Werkstudent", data["target_roles"])
        self.assertIn("Duales Studium", data["forbidden_fields"])
        self.assertEqual(r_empty.status_code, 200)
        self.assertEqual(r_empty.json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
