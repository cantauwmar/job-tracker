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


if __name__ == "__main__":
    unittest.main()
