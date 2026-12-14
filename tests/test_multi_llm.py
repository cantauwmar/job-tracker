import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from pydantic import BaseModel

from harness import llm
from harness.question_answerer import answer_form_questions
from main import app


class _DummySchema(BaseModel):
    ok: bool
    note: str


class TestMultiLlmSupport(unittest.TestCase):
    def test_openai_compat_strips_fences_and_parses_schema(self):
        captured = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "choices": [{"message": {"content": "```json\n{\"ok\": true, \"note\": \"OpenAI ok\"}\n```"}}]
            }
            resp.raise_for_status = MagicMock()
            return resp

        with patch.dict(os.environ, {"LLM_PROVIDER": "mistral", "LLM_API_KEY": "sk-test-mistral"}, clear=False), \
             patch("harness.llm.requests.post", side_effect=_fake_post):
            out = llm.generate_json("Test prompt", _DummySchema)

        self.assertTrue(out.ok)
        self.assertEqual(out.note, "OpenAI ok")
        self.assertEqual(captured["url"], "https://api.mistral.ai/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-test-mistral")
        self.assertEqual(captured["json"]["model"], "mistral-small-latest")

    def test_anthropic_messages_api_parses_schema(self):
        captured = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "content": [{"type": "text", "text": '{"ok": true, "note": "Claude ok"}'}]
            }
            resp.raise_for_status = MagicMock()
            return resp

        with patch.dict(os.environ, {"LLM_PROVIDER": "anthropic", "LLM_API_KEY": "sk-ant-test"}, clear=False), \
             patch("harness.llm.requests.post", side_effect=_fake_post):
            out = llm.generate_json("Test prompt", _DummySchema, tier="pro")

        self.assertTrue(out.ok)
        self.assertEqual(out.note, "Claude ok")
        self.assertEqual(captured["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(captured["headers"]["x-api-key"], "sk-ant-test")
        self.assertEqual(captured["json"]["model"], "claude-sonnet-4-6")

    def test_custom_ollama_works_without_api_key(self):
        def _fake_post(url, headers=None, json=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"choices": [{"message": {"content": "OK"}}]}
            resp.raise_for_status = MagicMock()
            return resp

        with patch.dict(
            os.environ,
            {"LLM_PROVIDER": "custom", "LLM_API_KEY": "", "LLM_BASE_URL": "http://localhost:11434/v1"},
            clear=False,
        ), patch("harness.llm.requests.post", side_effect=_fake_post):
            self.assertTrue(llm.has_llm_configured())
            reply = llm.generate_text("Antworte nur mit OK")

        self.assertEqual(reply, "OK")

    def test_privacy_scrubbing_active_with_non_gemini_provider(self):
        captured_bodies = []

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured_bodies.append(json["messages"][0]["content"])
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "choices": [{
                    "message": {
                        "content": '{"answers": [{"id": "caat_q_0", "answer": "Ich heiße [KANDIDAT_NAME]."}]}'
                    }
                }]
            }
            resp.raise_for_status = MagicMock()
            return resp

        profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika@example.com",
            "phone": "+49 170 1234567",
        }
        with patch.dict(os.environ, {"LLM_PROVIDER": "deepseek", "LLM_API_KEY": "sk-ds-test"}, clear=False), \
             patch("harness.llm.requests.post", side_effect=_fake_post):
            ans = answer_form_questions(
                questions=[{"id": "caat_q_0", "question": "Warum passt du zu uns?", "max_length": 300}],
                profile=profile,
                app_context={"company": "Acme GmbH", "position": "Werkstudent"},
            )

        self.assertEqual(len(captured_bodies), 1)
        self.assertNotIn("Erika Mustermann", captured_bodies[0])
        self.assertNotIn("erika@example.com", captured_bodies[0])
        self.assertEqual(ans[0]["answer"], "Ich heiße Erika Mustermann.")

    def test_settings_api_masks_llm_key_and_test_endpoint_uses_active_provider(self):
        def _fake_post(url, headers=None, json=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"choices": [{"message": {"content": "OK"}}]}
            resp.raise_for_status = MagicMock()
            return resp

        with tempfile.TemporaryDirectory() as td:
            with patch.dict(
                os.environ,
                {
                    "JOB_TRACKER_DATA_DIR": td,
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": "demo-openai-token-" + "x" * 10,
                },
                clear=False,
            ), patch("harness.llm.requests.post", side_effect=_fake_post):
                client = TestClient(app)
                s_res = client.get("/api/settings")
                self.assertEqual(s_res.status_code, 200)
                data = s_res.json()
                self.assertEqual(data["env"]["LLM_PROVIDER"], "openai")
                self.assertNotIn("demo-openai-token-", data["env"]["LLM_API_KEY"])
                self.assertIn("••••", data["env"]["LLM_API_KEY"])
                self.assertIn("anthropic", data["llm_presets"])
                self.assertTrue(data["diagnostics"]["gemini_configured"])

                t_res = client.post("/api/settings/test-gemini")
                self.assertEqual(t_res.status_code, 200)
                self.assertEqual(t_res.json()["provider"], "OpenAI (GPT)")
                self.assertEqual(t_res.json()["reply"], "OK")


if __name__ == "__main__":
    unittest.main()
