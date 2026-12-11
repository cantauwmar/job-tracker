import json
import unittest

from harness.question_answerer import answer_form_questions


class _DummyResponse:
    def __init__(self, text: str):
        self.text = text


class _CapturingModels:
    def __init__(self, captured: list):
        self._captured = captured

    def generate_content(self, model, contents, config):
        import re
        self._captured.append(contents)
        tokens = re.findall(r"\[[A-Z0-9_]+\]", contents)
        echo = tokens[0] if tokens else ""
        payload = {
            "answers": [
                {
                    "id": "q1",
                    "answer": f"Ich studiere Informatik und habe bereits KI-Agenten mit Python gebaut. Referenz: {echo}.",
                }
            ]
        }
        return _DummyResponse(json.dumps(payload, ensure_ascii=False))


class _DummyClient:
    def __init__(self, captured: list):
        self.models = _CapturingModels(captured)


class TestQuestionAnswererPrivacy(unittest.TestCase):
    def test_prompt_is_strictly_pseudonymized_and_unscrubbed_locally(self):
        captured = []
        profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika.mustermann@example.com",
            "phone": "+49 170 1234567",
            "street": "Musterweg 42",
            "zip": "10115",
            "city": "Berlin",
            "degree": "B.Sc. Informatik",
            "university": "TU Berlin",
            "semester": "5. Fachsemester",
            "skills": "Python, FastAPI, LLMs",
            "projects": [{"title": "CAAT", "tech": "Python, Gemini", "description": "Automatischer Bewerbungsassistent"}],
        }
        questions = [
            {
                "id": "q1",
                "question": "Warum willst du genau diese Stelle, und was hast du schon mit KI gebaut? (3-5 Sätze)",
                "max_length": 500,
            }
        ]
        answers = answer_form_questions(
            questions=questions,
            profile=profile,
            app_context={"company": "Acme GmbH", "position": "Werkstudent KI"},
            cover_letter="Kontakt: erika.mustermann@example.com, +49 170 1234567, Erika Mustermann",
            client=_DummyClient(captured),
        )

        self.assertEqual(len(captured), 1)
        sent_prompt = captured[0]
        # Strikte Privacy-Prüfung: keine Klartext-PII im API-Prompt
        for secret in ("Erika Mustermann", "erika.mustermann@example.com", "+49 170 1234567", "Musterweg 42"):
            self.assertNotIn(secret, sent_prompt)

        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["id"], "q1")
        # Kein roher Platzhalter darf nach unscrub() übrig bleiben
        self.assertNotRegex(answers[0]["answer"], r"\[[A-Z0-9_]+\]")


if __name__ == "__main__":
    unittest.main()
