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

    def test_build_eval_criteria_rejects_offtopic_engineering_and_fixes_numbering(self):
        student_profile = {
            "first_name": "Erika",
            "degree": "B.Sc. Informatik",
            "university": "TU Berlin",
            "semester": "5. Fachsemester",
        }
        student_settings = {
            "target_roles": "Werkstudent Softwareentwicklung, Bachelor",
            "location": "Berlin",
            "min_hourly_wage": 16.5,
        }
        criteria = scout._build_eval_criteria(student_settings, student_profile)
        self.assertEqual(criteria.count("\n    3. "), 1)
        self.assertIn("\n    4. Vollzeit- oder Senior-Positionen:", criteria)
        self.assertIn("\n    5. Schlechter Stundenlohn:", criteria)
        for keyword in (
            "Verfahrenstechnik",
            "Elektrotechnik",
            "Maschinenbau",
            "Softwarekenntnisse",
            "CAD",
            "MS Office",
            "Bachelor",
        ):
            self.assertIn(keyword, criteria)

        fulltime_criteria = scout._build_eval_criteria(
            {"target_roles": "Vollzeit Backend Developer", "location": "Berlin"},
            {"first_name": "Erika", "degree": "B.Sc. Informatik"},
        )
        self.assertNotIn("Vollzeit- oder Senior-Positionen:", fulltime_criteria)
        self.assertIn("\n    4. Schlechter Stundenlohn:", fulltime_criteria)

    def test_main_runs_dead_link_check_and_handles_errors_and_skip_env(self):
        import os

        base_patches = [
            patch.object(scout, "load_config", return_value={"settings": {}, "platforms": []}),
            patch.object(scout, "load_seen_cache", return_value={"urls": [], "signatures": []}),
            patch.object(scout, "save_seen_cache"),
            patch.object(scout, "run_multi_worker_scout", return_value=[]),
            patch.object(scout, "load_profile", return_value={}),
            patch.object(scout, "notify"),
        ]

        # 1. Default: cleanup_dead_drafts(dry_run=False) is called automatically
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CAAT_SKIP_DEAD_LINK_CHECK", None)
            with patch.object(
                scout,
                "cleanup_dead_drafts",
                return_value={"status": "ok", "checked": 3, "removed_count": 1, "removed": []},
            ) as mock_cleanup, patch.object(scout.requests, "get", side_effect=OSError("offline")):
                with base_patches[0], base_patches[1], base_patches[2], base_patches[3], base_patches[4], base_patches[5] as mock_notify:
                    scout.main()
                    mock_cleanup.assert_called_once_with(dry_run=False)
                    mock_notify.assert_called_once()

        # 2. Failure in cleanup_dead_drafts must not crash scout.main()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CAAT_SKIP_DEAD_LINK_CHECK", None)
            with patch.object(
                scout,
                "cleanup_dead_drafts",
                side_effect=RuntimeError("network timeout"),
            ) as mock_cleanup, patch.object(scout.requests, "get", side_effect=OSError("offline")):
                with base_patches[0], base_patches[1], base_patches[2], base_patches[3], base_patches[4], base_patches[5] as mock_notify:
                    scout.main()
                    mock_cleanup.assert_called_once_with(dry_run=False)
                    mock_notify.assert_called_once()

        # 3. Opt-out via CAAT_SKIP_DEAD_LINK_CHECK=1
        with patch.dict(os.environ, {"CAAT_SKIP_DEAD_LINK_CHECK": "1"}, clear=False):
            with patch.object(scout, "cleanup_dead_drafts") as mock_cleanup, patch.object(
                scout.requests, "get", side_effect=OSError("offline")
            ):
                with base_patches[0], base_patches[1], base_patches[2], base_patches[3], base_patches[4], base_patches[5] as mock_notify:
                    scout.main()
                    mock_cleanup.assert_not_called()
                    mock_notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
