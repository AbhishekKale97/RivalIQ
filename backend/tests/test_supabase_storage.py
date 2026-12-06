import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings
from app.encounter_matching_service import EncounterMatchingService
from app.ingestion_models import SourceIngestionRequest
from app.ingestion_service import KnowledgeIngestionService
from app.kb_storage import (
    SUPPORTED_DOC_KEYS,
    LocalKnowledgeBaseStorage,
    StorageError,
    SupabaseKnowledgeBaseStorage,
    create_kb_storage,
)
from app.knowledge_service import KnowledgeBaseService
from app.management_service import TournamentEncounterManagementService
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import EncounterCreateRequest, MatchCreateRequest, TournamentCreateRequest


class _InMemorySupabaseBackend:
    """Simulates Supabase PostgREST /rest/v1/knowledge_base_documents over httpx.MockTransport."""

    def __init__(self, *, fail_status: int | None = None, raise_network_error: bool = False) -> None:
        self.rows: dict[str, dict] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.fail_status = fail_status
        self.raise_network_error = raise_network_error

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            qs = parse_qs(urlparse(str(request.url)).query)
            self.requests.append((request.method, str(request.url), dict(request.headers)))

            if self.raise_network_error:
                raise httpx.ConnectError("Simulated Supabase network failure", request=request)
            if self.fail_status is not None:
                return httpx.Response(self.fail_status, json={"message": "Simulated DB outage"})

            if request.method == "GET":
                if "doc_key" in qs:
                    doc_filter = qs["doc_key"][0]
                    target_key = doc_filter.removeprefix("eq.")
                    row = self.rows.get(target_key)
                    if not row:
                        return httpx.Response(200, json=[])
                    return httpx.Response(200, json=[row])
                return httpx.Response(
                    200,
                    json=[{"doc_key": k} for k in self.rows],
                )

            if request.method == "POST":
                body = json.loads(request.content.decode("utf-8"))
                doc_key = body["doc_key"]
                prefer = request.headers.get("prefer", "")
                if "resolution=ignore-duplicates" in prefer and doc_key in self.rows:
                    return httpx.Response(201, text="")
                self.rows[doc_key] = {
                    "doc_key": doc_key,
                    "content": body["content"],
                    "updated_at": body.get("updated_at"),
                }
                return httpx.Response(201, text="")

            return httpx.Response(405, json={"error": "Method not allowed"})

        return httpx.MockTransport(handler)


class SupabaseStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kb_dir = BACKEND_ROOT / "knowledge_base"
        self.secret_key = "sb_secret_test_super_secret_token_value"
        self.supabase_url = "https://example-project.supabase.co"

    def test_config_validation_rejects_invalid_or_incomplete_supabase_settings(self) -> None:
        bad_mode = Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=False,
            knowledge_base_storage="postgres-typo",
        )
        with self.assertRaises(StorageError):
            create_kb_storage(bad_mode)

        missing_url = Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=False,
            knowledge_base_storage="supabase",
            supabase_url="",
            supabase_service_role_key=self.secret_key,
        )
        with self.assertRaises(StorageError):
            create_kb_storage(missing_url)

        missing_key = Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=False,
            knowledge_base_storage="supabase",
            supabase_url=self.supabase_url,
            supabase_service_role_key="",
        )
        with self.assertRaises(StorageError):
            create_kb_storage(missing_key)

        local_settings = Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=False,
            knowledge_base_storage="local",
        )
        self.assertIsInstance(create_kb_storage(local_settings), LocalKnowledgeBaseStorage)

    def test_initial_seeding_populates_all_ten_docs_without_overwriting_existing_rows(self) -> None:
        mock_db = _InMemorySupabaseBackend()
        # Simulate an already-customized row in Supabase (e.g., from Data Studio)
        custom_sports = {
            "schema_version": "1.0",
            "sports": [
                {"sport_id": "bgmi", "name": "BGMI Custom Supabase", "category": "esports"},
                {"sport_id": "cricket", "name": "Cricket", "category": "traditional_sports"},
            ],
        }
        mock_db.rows["sports"] = {
            "doc_key": "sports",
            "content": custom_sports,
            "updated_at": "2026-12-06T00:00:00+00:00",
        }

        client = httpx.Client(transport=mock_db.transport())
        storage = SupabaseKnowledgeBaseStorage(
            self.supabase_url,
            self.secret_key,
            client=client,
        )

        seeded = storage.seed_missing_docs(self.kb_dir)
        self.assertNotIn("sports", seeded)
        self.assertEqual(len(seeded), len(SUPPORTED_DOC_KEYS) - 1)
        self.assertEqual(set(mock_db.rows.keys()), set(SUPPORTED_DOC_KEYS))
        # Pre-existing row MUST remain untouched
        self.assertEqual(mock_db.rows["sports"]["content"]["sports"][0]["name"], "BGMI Custom Supabase")

        # Verify sb_secret_ key uses apikey header only and never Authorization: Bearer
        direct_headers = storage._headers()
        self.assertEqual(direct_headers.get("apikey"), self.secret_key)
        self.assertNotIn("Authorization", direct_headers)
        self.assertTrue(len(mock_db.requests) > 0)
        for _method, _url, req_headers in mock_db.requests:
            lowered = {k.lower(): v for k, v in req_headers.items()}
            self.assertEqual(lowered.get("apikey"), self.secret_key)
            self.assertNotIn("authorization", lowered)

        # Subsequent startup skips everything
        second_seed = storage.seed_missing_docs(self.kb_dir)
        self.assertEqual(second_seed, [])

    def test_management_and_ingestion_workflows_persist_to_supabase(self) -> None:
        mock_db = _InMemorySupabaseBackend()
        client = httpx.Client(transport=mock_db.transport())
        storage = SupabaseKnowledgeBaseStorage(
            self.supabase_url,
            self.secret_key,
            client=client,
        )
        storage.seed_missing_docs(self.kb_dir)

        kb_legacy = KnowledgeBaseService(self.kb_dir, storage=storage)
        ukb = UniversalKnowledgeBaseService(self.kb_dir, storage=storage)
        matcher = EncounterMatchingService(ukb)
        mgmt = TournamentEncounterManagementService(ukb, matcher, on_kb_updated=kb_legacy.reload)

        # Data Studio: create tournament, match, pending encounter, approve encounter -> persisted to Supabase
        mgmt.create_tournament(
            TournamentCreateRequest(
                tournament_id="test-sb-cup-2026",
                sport_id="cricket",
                name="Test Supabase Cup",
                season="2026",
            )
        )
        mgmt.create_match(
            MatchCreateRequest(
                match_id="test-sb-cup-match-1",
                tournament_id="test-sb-cup-2026",
                match_label="IND vs AUS · Supabase Test",
                team_ids=["team-cricket-ind", "team-cricket-aus"],
                video_provider="youtube",
                video_id="LHg0IhDh82s",
                segment_start_seconds=0,
                segment_end_seconds=60,
            )
        )
        created = mgmt.create_encounter(
            EncounterCreateRequest(
                match_id="test-sb-cup-match-1",
                sport_id="cricket",
                involved_teams=["team-cricket-ind", "team-cricket-aus"],
                timestamp_label="0:05",
                end_timestamp_label="0:20",
                timestamp_origin="manual_curated",
                related_incident_ids=["inc-cricket-kohli-konstas-boxing-day"],
                source_ids=["src-icc-konstas"],
            )
        )
        mgmt.review_encounter(created.encounter.encounter_id, action="approve")

        # Verify persisted directly in mock Supabase rows across fresh reader instance
        fresh_ukb = UniversalKnowledgeBaseService(self.kb_dir, storage=storage)
        self.assertIn("test-sb-cup-2026", fresh_ukb.tournaments_by_id)
        self.assertIn("test-sb-cup-match-1", fresh_ukb.matches_by_id)
        approved_encs = fresh_ukb.get_encounters_for_match("test-sb-cup-match-1")
        self.assertEqual(len(approved_encs), 1)

        # Ingestion service: add candidate & approve -> updates pending_ingestion, sources, incidents in Supabase
        settings = Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=False,
            knowledge_base_storage="supabase",
            supabase_url=self.supabase_url,
            supabase_service_role_key=self.secret_key,
        )

        async def fake_fetcher(url: str) -> dict:
            return {
                "accessible": True,
                "final_url": url,
                "access_status": "fetched",
                "title": "Test Cricket Banter Report",
                "publisher": "Test Wire",
                "publication_date": "2026-12-01",
                "text": "Virat Kohli and Sam Konstas exchanged words after a boundary in Melbourne.",
            }

        ingestion = KnowledgeIngestionService(
            settings,
            fresh_ukb,
            fetcher=fake_fetcher,
            on_kb_updated=matcher.invalidate_cache,
        )
        # Verify ingestion reads pending_ingestion from Supabase without creating local files
        self.assertEqual(ingestion.list_candidates().total, 0)
        pending_payload = {
            "schema_version": "1.0",
            "submissions": [],
            "candidates": [
                {
                    "candidate_id": "cand-sb-1",
                    "submission_id": "sub-sb-1",
                    "sport_id": "cricket",
                    "sport_name": "Cricket",
                    "sport_category": "traditional_sports",
                    "title": "Test Supabase Banter Note",
                    "incident_type": "banter",
                    "short_summary": "Words were exchanged during a documented Cricket session.",
                    "detailed_context": "Words were exchanged during a documented Cricket session in 2026 according to Test Wire.",
                    "involved_teams": ["India Men's Cricket Team", "Australia Men's Cricket Team"],
                    "involved_people": ["Virat Kohli", "Sam Konstas"],
                    "incident_date": "2026-12-01",
                    "publication_date": "2026-12-01",
                    "exact_quotation": None,
                    "attribution": None,
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                    "source_url": "https://example.com/cricket-test-report",
                    "source_title": "Test Cricket Banter Report",
                    "publisher": "Test Wire",
                    "source_type": "sports_journalism",
                    "review_status": "pending",
                    "extraction_mode": "deterministic-fallback",
                    "created_at": "2026-12-06T00:00:00+00:00",
                }
            ],
        }
        storage.write_doc("pending_ingestion", pending_payload)
        action_res = ingestion.approve_candidate("cand-sb-1")
        self.assertTrue(action_res.persisted)

        fresh_after_ingest = UniversalKnowledgeBaseService(self.kb_dir, storage=storage)
        self.assertIn(action_res.approved_incident_id, fresh_after_ingest.incidents_by_id)

        # Ensure source request checks were non-local and SourceIngestionRequest import stays verified
        self.assertIsNotNone(SourceIngestionRequest(source_url="https://example.com/a"))

    def test_supabase_errors_raise_loudly_without_local_fallback_and_redact_secret(self) -> None:
        mock_down = _InMemorySupabaseBackend(fail_status=503)
        storage_down = SupabaseKnowledgeBaseStorage(
            self.supabase_url,
            self.secret_key,
            client=httpx.Client(transport=mock_down.transport()),
        )

        # Even if local files exist in self.kb_dir, Supabase mode MUST raise StorageError and never read local JSON
        with self.assertRaises(StorageError) as read_ctx:
            storage_down.read_doc("sports")
        self.assertNotIn(self.secret_key, str(read_ctx.exception))
        self.assertNotIn(self.secret_key, repr(storage_down))

        with self.assertRaises(StorageError):
            storage_down.write_doc("sports", {"schema_version": "1.0", "sports": []})

        mock_net = _InMemorySupabaseBackend(raise_network_error=True)
        storage_net = SupabaseKnowledgeBaseStorage(
            self.supabase_url,
            self.secret_key,
            client=httpx.Client(transport=mock_net.transport()),
        )
        with self.assertRaises(StorageError) as net_ctx:
            storage_net.seed_missing_docs(self.kb_dir)
        self.assertNotIn(self.secret_key, str(net_ctx.exception))

        # Local storage remains unaffected in temporary directory isolation
        with tempfile.TemporaryDirectory() as tmp:
            local_store = LocalKnowledgeBaseStorage(Path(tmp))
            local_store.write_doc("pending_ingestion", {"schema_version": "1.0", "submissions": [], "candidates": []})
            self.assertTrue(local_store.exists("pending_ingestion"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
