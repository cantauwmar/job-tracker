import json
import unittest
from unittest.mock import patch

import harness.scout as scout


class _FakeResp:
    def __init__(self, payload: dict):
        self.text = json.dumps(payload, ensure_ascii=False)


class _FakeModels:
    def __init__(self, captured_prompts: list):
        self._captured = captured_prompts
        self.calls = 0

    def generate_content(self, model, contents, config):
        self._captured.append(contents)
        self.calls += 1
        # Erste Anfrage: Batch-Schema mit 1 fehlenden Index (idx=1 fehlt) -> testet Fallback!
        if self.calls == 1:
            return _FakeResp(
                {
                    "results": [
                        {
                            "idx": 0,
                            "is_match": True,
                            "company": "Acme GmbH",
                            "position": "Werkstudent Python",
                            "job_type": "IT-Werkstudent",
                            "hourly_wage": 19.0,
                            "estimated_wage": None,
                            "hours_per_week": "15-20",
                            "location": "Berlin",
                            "reason": "Python Werkstudent passt gut.",
                        }
                    ]
                }
            )
        # Zweite Anfrage: Einzel-Fallback für idx=1
        return _FakeResp(
            {
                "is_match": False,
                "company": "Beta AG",
                "position": "Call Center",
                "job_type": "Sonstige",
                "hourly_wage": None,
                "estimated_wage": None,
                "hours_per_week": "20",
                "location": "Berlin",
                "reason": "Nicht-technische Tätigkeit.",
            }
        )


class _FakeClient:
    def __init__(self, captured_prompts: list):
        self.models = _FakeModels(captured_prompts)


class TestScoutBatchEvaluation(unittest.TestCase):
    def test_batch_eval_scrubs_pii_and_falls_back_for_missing_index(self):
        captured = []
        fake_client = _FakeClient(captured)
        fake_profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "degree": "B.Sc. Informatik",
            "university": "TU Berlin",
            "semester": "5. Fachsemester",
            "email": "erika.mustermann@example.com",
        }
        with patch.object(scout, "_get_client", return_value=fake_client), patch.object(
            scout, "load_profile", return_value=fake_profile
        ):
            results = scout.evaluate_jobs_batch(
                [
                    "Titel: Werkstudent Python\nBeschreibung: Python & FastAPI",
                    "Titel: Call Center Agent\nBeschreibung: Outbound Telefonie",
                ],
                settings={"min_hourly_wage": 16.5, "location": "Berlin"},
            )

        self.assertEqual(len(results), 2)
        self.assertTrue(results[0].is_match)
        self.assertEqual(results[0].company, "Acme GmbH")
        self.assertFalse(results[1].is_match)
        self.assertEqual(results[1].company, "Beta AG")
        # Privacy: keine Klartext-PII in Prompts
        for prompt in captured:
            self.assertNotIn("Erika Mustermann", prompt)
            self.assertNotIn("erika.mustermann@example.com", prompt)


if __name__ == "__main__":
    unittest.main()
