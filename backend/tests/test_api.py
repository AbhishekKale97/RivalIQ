import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from google.genai import errors as genai_errors

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings
from app.gemini_service import CompanionAIService, _sanitize_error
from app.knowledge_service import KnowledgeBaseService
from app.main import app


class RivalIQBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _unconfigured_settings(self) -> Settings:
        return Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=False,
        )

    def test_health_endpoint_reports_demo_fallback_when_key_missing(self) -> None:
        with patch("app.main.get_settings", return_value=self._unconfigured_settings()):
            res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["mode"], "demo-fallback")
        self.assertFalse(body["gemini_configured"])
        self.assertEqual(body["tournament_capacity"], 16)
        self.assertGreaterEqual(body["loaded_teams"], 2)
        self.assertGreaterEqual(body["loaded_stories"], 6)

    def test_stories_endpoint_and_filters(self) -> None:
        res = self.client.get("/api/stories?match_id=bgms-s5-gf-d1-m6")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["max_teams"], 16)
        self.assertEqual(len(body["stories"]), 6)
        self.assertGreaterEqual(len(body["suggested_questions"]), 4)

        proposal_res = self.client.get("/api/stories?classification=attributed_proposal")
        self.assertEqual(proposal_res.status_code, 200)
        proposal_stories = proposal_res.json()["stories"]
        self.assertEqual(len(proposal_stories), 1)
        self.assertEqual(proposal_stories[0]["story_id"], "aaru-informal-proposal")

    def test_chat_demo_fallback_for_covered_questions(self) -> None:
        questions = [
            ("Why are SouL and OG fighting over Jonny Compound?", "Jonny Compound"),
            ("What was Aaru's ceasefire proposal?", "informal"),
            ("What happened between Atanki and Goblin?", "Atanki"),
            ("Did Team SouL post Gunday?", "Gunday"),
        ]
        with patch("app.main.get_settings", return_value=self._unconfigured_settings()):
            for q, expected_term in questions:
                res = self.client.post("/api/chat", json={"question": q})
                self.assertEqual(res.status_code, 200)
                body = res.json()
                self.assertEqual(body["mode"], "demo-fallback")
                self.assertTrue(body["grounded"])
                self.assertEqual(len(body["sections"]), 5)
                self.assertIn(expected_term.lower(), body["answer"].lower())
                self.assertGreaterEqual(len(body["sources"]), 1)

    def test_chat_rejects_unverified_timestamps_and_unrelated_questions(self) -> None:
        with patch("app.main.get_settings", return_value=self._unconfigured_settings()):
            timestamp_res = self.client.post(
                "/api/chat",
                json={"question": "What exact timestamp did Atanki eliminate Goblin?"},
            )
            self.assertEqual(timestamp_res.status_code, 200)
            ts_body = timestamp_res.json()
            self.assertIn("not available", ts_body["answer"].lower())
            self.assertEqual(ts_body["sources"], [])

            unrelated_res = self.client.post(
                "/api/chat",
                json={"question": "Who won the 2024 Olympics 100m sprint?"},
            )
            self.assertEqual(unrelated_res.status_code, 200)
            un_body = unrelated_res.json()
            self.assertIn("not available", un_body["answer"].lower())
            self.assertEqual(un_body["sources"], [])

    def test_gemini_service_grounded_mode_with_mocked_client(self) -> None:
        kb = KnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        service = CompanionAIService(settings, kb)

        fake_payload = json.dumps(
            {
                "information_available": True,
                "unavailable_message": "",
                "backstory": "Team SouL and Orangutan had tension over Erangel drop areas near Jonny Compound.",
                "what_happened": "Aaru proposed an informal territorial understanding covering Rozhok, Jonny Compound, School, and Apartments; it was not an official tournament agreement.",
                "why_it_matters": "Jonny Compound sits between Rozhok and School/Apartments, shaping early looting and rotation paths.",
                "the_bigger_picture": "This informal proposal became part of the broader BGMS Season 5 Grand Finals rivalry.",
                "sources_and_confidence": "Attributed proposal from Aaru's livestream, distinct from official tournament rules.",
                "used_story_ids": ["aaru-informal-proposal"],
                "classification": "Attributed Proposal + Clarification",
            }
        )

        with patch("app.gemini_service.genai.Client") as mock_client_cls:
            mock_client = mock_client_cls.return_value
            mock_client.models.generate_content.return_value = SimpleNamespace(text=fake_payload)

            import asyncio

            result = asyncio.run(
                service.answer_question("What was Aaru's ceasefire proposal?", "bgms-s5-gf-d1-m6")
            )

        self.assertEqual(result.mode, "gemini")
        self.assertEqual(result.provider_label, "Gemini (gemini-3.5-flash-lite)")
        self.assertTrue(result.grounded)
        self.assertEqual(len(result.sections), 5)
        self.assertEqual(result.sections[0].heading, "1. BACKSTORY")
        self.assertEqual(result.sections[4].heading, "5. SOURCES & CONFIDENCE")
        self.assertEqual(len(result.sources), 1)
        self.assertEqual(result.sources[0].story_id, "aaru-informal-proposal")
        self.assertNotIn("test-key-never-exposed", result.model_dump_json())

    def test_error_sanitizer_redacts_api_keys(self) -> None:
        raw = RuntimeError("HTTP 403 failed for api_key=AIzaSyDummyKey1234567890")
        safe = _sanitize_error(raw)
        self.assertNotIn("AIzaSyDummyKey1234567890", safe)
        self.assertIn("[REDACTED", safe)

    def test_gemini_retries_next_model_on_503_server_error(self) -> None:
        kb = KnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        service = CompanionAIService(settings, kb)
        fake_payload = json.dumps(
            {
                "information_available": True,
                "unavailable_message": "",
                "backstory": "Rozhok and School/Apartments bordered Jonny Compound.",
                "what_happened": "Aaru proposed an informal territorial understanding (not an official agreement).",
                "why_it_matters": "It affected early compound control and rotations.",
                "the_bigger_picture": "It framed the SouL vs OG rivalry in BGMS Season 5.",
                "sources_and_confidence": "Attributed proposal from Aaru's livestream.",
                "used_story_ids": ["aaru-informal-proposal"],
                "classification": "Attributed Proposal",
            }
        )

        call_models = []

        def fake_generate_content(*, model, contents, config):
            call_models.append(model)
            if model == "gemini-3.5-flash-lite":
                raise genai_errors.ServerError(
                    503,
                    {"error": {"code": 503, "message": "High demand", "status": "UNAVAILABLE"}},
                    None,
                )
            return SimpleNamespace(text=fake_payload)

        with patch("app.gemini_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.side_effect = fake_generate_content
            import asyncio

            result = asyncio.run(
                service.answer_question("What was Aaru's ceasefire proposal?", "bgms-s5-gf-d1-m6")
            )

        self.assertEqual(call_models, ["gemini-3.5-flash-lite", "gemini-3.5-flash"])
        self.assertEqual(result.mode, "gemini")
        self.assertEqual(result.provider_label, "Gemini (gemini-3.5-flash)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
