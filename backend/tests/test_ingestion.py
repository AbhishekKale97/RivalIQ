import asyncio
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings
from app.encounter_matching_service import EncounterMatchingService
from app.ingestion_models import SourceIngestionRequest
from app.ingestion_service import KnowledgeIngestionService, _HTMLContentExtractor
from app.main import app
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import EncounterMatchRequest


class IngestionPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.kb_dir = Path(self.tmpdir.name) / "knowledge_base"
        shutil.copytree(BACKEND_ROOT / "knowledge_base", self.kb_dir)
        # Ensure clean pending file inside temp test dir
        pending_path = self.kb_dir / "pending_ingestion.json"
        if pending_path.exists():
            pending_path.unlink()

        self.settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=True,
        )
        self.kb = UniversalKnowledgeBaseService(self.kb_dir)
        self.matcher = EncounterMatchingService(self.kb)
        self.initial_bgmi_count = len(self.kb.get_incidents(sport_id="bgmi"))
        self.initial_cricket_count = len(self.kb.get_incidents(sport_id="cricket"))

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_html_parser_extracts_title_meta_and_text(self) -> None:
        html = """
        <html>
          <head>
            <title>Cricket Rivalry Recap</title>
            <meta property="og:site_name" content="Esports & Sports Wire" />
            <meta property="article:published_time" content="2026-05-14T10:00:00Z" />
            <script>console.log("ignore me")</script>
          </head>
          <body>
            <p>Mumbai Blaze and Delhi Capitals clashed after pre-match remarks.</p>
          </body>
        </html>
        """
        parser = _HTMLContentExtractor()
        parser.feed(html)
        self.assertEqual(" ".join(parser.title_parts), "Cricket Rivalry Recap")
        self.assertEqual(parser.meta["og:site_name"], "Esports & Sports Wire")
        self.assertEqual(parser.meta["article:published_time"][:10], "2026-05-14")
        body_text = " ".join(parser.text_parts)
        self.assertIn("Mumbai Blaze", body_text)
        self.assertNotIn("ignore me", body_text)

    def test_extraction_pending_approve_reject_and_matcher_integration(self) -> None:
        source_text = (
            "During the May 10 press conference, Mumbai Blaze captain Rohit said: "
            "\"We always target their middle order in high-pressure chases.\" "
            "Meanwhile, Chennai Kings fast bowler Arjun dismissed Rohit twice in the qualifier."
        )

        async def fake_fetcher(url: str) -> dict:
            return {
                "accessible": True,
                "access_status": "fetched",
                "final_url": url,
                "title": "Blaze vs Kings Qualifier Story",
                "publisher": "Sports Wire",
                "publication_date": "2026-05-11",
                "text": source_text,
            }

        service = KnowledgeIngestionService(self.settings, self.kb, fetcher=fake_fetcher)

        gemini_output = json.dumps(
            {
                "incidents": [
                    {
                        "sport_id": "cricket",
                        "sport_name": "Cricket",
                        "sport_category": "traditional_sports",
                        "title": "Rohit's Pre-Match Middle-Order Remark",
                        "incident_type": "interview_statement",
                        "short_summary": "Mumbai Blaze captain Rohit commented on targeting Chennai Kings' middle order in high-pressure chases.",
                        "detailed_context": "At a May 10 press conference, Rohit shared Mumbai Blaze's tactical focus against Chennai Kings.",
                        "involved_teams": ["Mumbai Blaze", "Chennai Kings"],
                        "involved_people": ["Rohit"],
                        "incident_date": "2026-05-10",
                        "publication_date": "2026-05-11",
                        "exact_quotation": "We always target their middle order in high-pressure chases.",
                        "attribution": "Rohit (Mumbai Blaze Captain)",
                        "attribution_type": "verified_fact",  # Should be downgraded automatically because attribution is set
                    },
                    {
                        "sport_id": "cricket",
                        "sport_name": "Cricket",
                        "sport_category": "traditional_sports",
                        "title": "Hallucinated Quote Test Incident",
                        "incident_type": "banter",
                        "short_summary": "Chennai Kings bowler Arjun dismissed Rohit twice in the qualifier.",
                        "detailed_context": "Reported qualifier clash between Mumbai Blaze and Chennai Kings.",
                        "involved_teams": ["Mumbai Blaze", "Chennai Kings"],
                        "involved_people": ["Arjun", "Rohit"],
                        "incident_date": None,
                        "publication_date": "2026-05-11",
                        "exact_quotation": "This fabricated quote never appeared in the article!",
                        "attribution": None,
                        "attribution_type": "reported_event",
                    },
                ]
            }
        )

        with patch("app.ingestion_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=gemini_output
            )
            ingest_res = asyncio.run(
                service.ingest_source(
                    SourceIngestionRequest(
                        source_url="https://example.com/blaze-vs-kings",
                        sport_hint="cricket",
                    )
                )
            )

        self.assertTrue(ingest_res.accessible)
        self.assertEqual(ingest_res.extracted_count, 2)
        cand_approve, cand_reject = ingest_res.candidates

        # 1. Grounding checks: verified verbatim quote kept; hallucinated quote stripped
        self.assertEqual(
            cand_approve.exact_quotation,
            "We always target their middle order in high-pressure chases.",
        )
        self.assertIsNone(cand_reject.exact_quotation)
        # Attributed claim cannot be labeled Verified fact
        self.assertEqual(cand_approve.attribution_type, "attributed_claim")
        self.assertEqual(cand_approve.verification_status, "Attributed claim")
        self.assertEqual(cand_approve.review_status, "pending")

        # 2. Pending incidents must NOT appear in live KB or Phase 2 matching
        self.assertEqual(len(self.kb.get_incidents(sport_id="cricket")), self.initial_cricket_count)
        pre_match = self.matcher.match_encounter(
            EncounterMatchRequest(
                sport_id="cricket",
                match_id="cric-test-1",
                involved_teams=["Mumbai Blaze", "Chennai Kings"],
            )
        )
        self.assertFalse(pre_match.show_card)

        # 3. Reject second candidate -> NOT persisted
        reject_res = service.reject_candidate(cand_reject.candidate_id)
        self.assertFalse(reject_res.persisted)
        self.assertEqual(reject_res.candidate.review_status, "rejected")
        self.assertEqual(len(self.kb.get_incidents(sport_id="cricket")), self.initial_cricket_count)

        # 4. Approve first candidate -> persisted & retrievable via Phase 2 Encounter Matching!
        approve_res = service.approve_candidate(cand_approve.candidate_id)
        self.assertTrue(approve_res.persisted)
        self.assertEqual(approve_res.candidate.review_status, "approved")
        self.assertIsNotNone(approve_res.approved_incident_id)

        cricket_incidents = self.kb.get_incidents(sport_id="cricket")
        self.assertEqual(len(cricket_incidents), self.initial_cricket_count + 1)
        approved_item = next(
            it for it in cricket_incidents if it.incident.incident_id == approve_res.approved_incident_id
        )
        self.assertEqual(approved_item.incident.verification_status, "Attributed claim")

        post_match = self.matcher.match_encounter(
            EncounterMatchRequest(
                sport_id="cricket",
                match_id="cric-test-1",
                involved_teams=["Mumbai Blaze", "Chennai Kings"],
            )
        )
        self.assertTrue(post_match.show_card)
        self.assertIn(approve_res.approved_incident_id, post_match.relevant_incident_ids)

        # 5. Duplicate source URL is blocked on re-submission
        dup_res = asyncio.run(
            service.ingest_source(
                SourceIngestionRequest(source_url="https://example.com/blaze-vs-kings/")
            )
        )
        self.assertFalse(dup_res.accessible)
        self.assertEqual(dup_res.access_status, "duplicate_source")

        # 6. Original BGMI incidents remain completely intact
        self.assertEqual(len(self.kb.get_incidents(sport_id="bgmi")), self.initial_bgmi_count)

    def test_inaccessible_url_reports_clear_error_without_fabricating(self) -> None:
        async def failing_fetcher(url: str) -> dict:
            return {
                "accessible": False,
                "access_status": "http_403",
                "error_message": "Source URL returned HTTP 403 and could not be accessed.",
            }

        service = KnowledgeIngestionService(self.settings, self.kb, fetcher=failing_fetcher)
        res = asyncio.run(
            service.ingest_source(SourceIngestionRequest(source_url="https://blocked.example.com/post"))
        )
        self.assertFalse(res.accessible)
        self.assertEqual(res.access_status, "http_403")
        self.assertIn("403", res.error_message)
        self.assertEqual(res.extracted_count, 0)
        self.assertEqual(res.candidates, [])

    def test_api_candidates_endpoint_returns_clean_shape(self) -> None:
        client = TestClient(app)
        res = client.get("/api/ingestion/candidates?review_status=pending")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("pending_count", body)
        self.assertIn("candidates", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
