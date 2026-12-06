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

import app.main as main_module
from app.config import Settings
from app.encounter_matching_service import EncounterMatchingService
from app.ingestion_service import KnowledgeIngestionService
from app.management_service import ConflictError, TournamentEncounterManagementService
from app.story_intelligence_service import RivalryStoryIntelligenceService
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import (
    EncounterCreateRequest,
    MatchCreateRequest,
    MatchEncounterRecord,
    TournamentCreateRequest,
)


class TournamentEncounterManagementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.kb_dir = Path(self.tmpdir.name) / "knowledge_base"
        self.kb_dir.mkdir(parents=True, exist_ok=True)

        (self.kb_dir / "sports.json").write_text(
            json.dumps(
                {
                    "sports": [
                        {
                            "sport_id": "cricket",
                            "name": "Cricket",
                            "category": "traditional_sports",
                        },
                        {
                            "sport_id": "football",
                            "name": "Football",
                            "category": "traditional_sports",
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.kb_dir / "teams.json").write_text(
            json.dumps(
                {
                    "teams": [
                        {"team_id": "mumbai-xi", "name": "Mumbai XI", "sport_id": "cricket"},
                        {"team_id": "chennai-xi", "name": "Chennai XI", "sport_id": "cricket"},
                        {"team_id": "delhi-xi", "name": "Delhi XI", "sport_id": "cricket"},
                        {"team_id": "metro-fc", "name": "Metro FC", "sport_id": "football"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.kb_dir / "people.json").write_text(
            json.dumps(
                {
                    "people": [
                        {
                            "person_id": "rohan",
                            "name": "Rohan",
                            "associated_teams": ["mumbai-xi"],
                            "sport_id": "cricket",
                        },
                        {
                            "person_id": "vikram",
                            "name": "Vikram",
                            "associated_teams": ["chennai-xi"],
                            "sport_id": "cricket",
                        },
                        {
                            "person_id": "kabir",
                            "name": "Kabir",
                            "associated_teams": ["delhi-xi"],
                            "sport_id": "cricket",
                        },
                        {
                            "person_id": "leo",
                            "name": "Leo",
                            "associated_teams": ["metro-fc"],
                            "sport_id": "football",
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.kb_dir / "sources.json").write_text(
            json.dumps(
                {
                    "sources": [
                        {
                            "source_id": "src-press-2025",
                            "source_type": "article",
                            "source_origin": "original_external",
                            "publisher": "Sports Chronicle",
                            "title": "2025 Qualifier Captains Exchange",
                            "url": "https://example.com/2025-qualifier-exchange",
                            "publication_date": "2025-05-12",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.kb_dir / "incidents.json").write_text(
            json.dumps(
                {
                    "incidents": [
                        {
                            "incident_id": "inc-cric-2025-dispute",
                            "title": "Mumbai XI vs Chennai XI 2025 Qualifier Dispute",
                            "sport_id": "cricket",
                            "incident_type": "dispute",
                            "short_summary": "Mumbai XI captain Rohan and Chennai XI bowler Vikram had a heated post-match exchange in the 2025 qualifier.",
                            "detailed_context": "Both sides disagreed over a late boundary call in the 2025 qualifier.",
                            "involved_people": ["rohan", "vikram"],
                            "involved_teams": ["mumbai-xi", "chennai-xi"],
                            "incident_date": "2025-05-11",
                            "source_ids": ["src-press-2025"],
                            "attribution_type": "reported_event",
                            "verification_status": "Reported event",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.kb_dir / "tournaments.json").write_text(
            json.dumps({"schema_version": "1.0", "tournaments": []}),
            encoding="utf-8",
        )
        (self.kb_dir / "matches.json").write_text(
            json.dumps({"schema_version": "1.0", "matches": []}),
            encoding="utf-8",
        )
        (self.kb_dir / "encounters.json").write_text(
            json.dumps({"schema_version": "1.0", "encounters": []}),
            encoding="utf-8",
        )

        self.settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=self.kb_dir,
            env_file_exists=True,
        )
        self.kb = UniversalKnowledgeBaseService(self.kb_dir)
        self.story_intel = RivalryStoryIntelligenceService(settings=self.settings)
        self.matcher = EncounterMatchingService(self.kb, story_intelligence=self.story_intel)
        self.mgmt = TournamentEncounterManagementService(self.kb, self.matcher)

    def test_tournament_and_match_creation_validation_and_association(self) -> None:
        # Reject unknown sport
        with self.assertRaises(ValueError):
            self.mgmt.create_tournament(
                TournamentCreateRequest(sport_id="badminton", name="Open Cup", season="2026")
            )

        t = self.mgmt.create_tournament(
            TournamentCreateRequest(
                sport_id="cricket",
                name="Premier League",
                season="2026",
                max_teams=10,
            )
        )
        self.assertEqual(t.sport_id, "cricket")
        self.assertEqual(t.season, "2026")

        # Prevent duplicate tournament
        with self.assertRaises(ConflictError):
            self.mgmt.create_tournament(
                TournamentCreateRequest(sport_id="cricket", name="Premier League", season="2026")
            )

        # Reject cross-sport team in match
        with self.assertRaises(ValueError):
            self.mgmt.create_match(
                MatchCreateRequest(
                    tournament_id=t.tournament_id,
                    match_label="Match 1",
                    team_ids=["mumbai-xi", "metro-fc"],
                    duration_seconds=3600,
                )
            )

        # Reject segment exceeding match duration
        with self.assertRaises(ValueError):
            self.mgmt.create_match(
                MatchCreateRequest(
                    tournament_id=t.tournament_id,
                    match_label="Match 1",
                    team_ids=["mumbai-xi", "chennai-xi"],
                    duration_seconds=600,
                    segment_start_seconds=0,
                    segment_end_seconds=900,
                )
            )

        m = self.mgmt.create_match(
            MatchCreateRequest(
                tournament_id=t.tournament_id,
                match_label="Qualifier 1",
                team_ids=["mumbai-xi", "chennai-xi"],
                duration_seconds=3600,
                broadcast_info="Host Broadcaster Stream",
            )
        )
        detail = self.mgmt.get_tournament_detail(t.tournament_id)
        self.assertEqual(len(detail.matches), 1)
        self.assertEqual(detail.matches[0].match_id, m.match.match_id)

    def test_encounter_validation_duplicates_approval_rejection_and_phase5_timeline(self) -> None:
        t = self.mgmt.create_tournament(
            TournamentCreateRequest(sport_id="cricket", name="Super Cup", season="2026")
        )
        m = self.mgmt.create_match(
            MatchCreateRequest(
                tournament_id=t.tournament_id,
                match_label="Eliminator",
                team_ids=["mumbai-xi", "chennai-xi", "delhi-xi"],
                duration_seconds=1800,
            )
        )
        match_id = m.match.match_id

        # Invalid timestamp format
        with self.assertRaises(ValueError):
            self.mgmt.create_encounter(
                EncounterCreateRequest(
                    match_id=match_id,
                    involved_teams=["mumbai-xi", "chennai-xi"],
                    timestamp_label="12:75",
                )
            )

        # Timestamp exceeding match duration (1800s)
        with self.assertRaises(ValueError):
            self.mgmt.create_encounter(
                EncounterCreateRequest(
                    match_id=match_id,
                    involved_teams=["mumbai-xi", "chennai-xi"],
                    timestamp_label="35:00",
                )
            )

        # Non-existent or cross-sport participant
        with self.assertRaises(ValueError):
            self.mgmt.create_encounter(
                EncounterCreateRequest(
                    match_id=match_id,
                    involved_teams=["mumbai-xi", "unknown-team"],
                    timestamp_label="05:00",
                )
            )
        with self.assertRaises(ValueError):
            self.mgmt.create_encounter(
                EncounterCreateRequest(
                    match_id=match_id,
                    involved_teams=["mumbai-xi", "metro-fc"],
                    timestamp_label="05:00",
                )
            )

        # Provenance mismatch prevented by Pydantic model
        with self.assertRaises(ValueError):
            MatchEncounterRecord(
                encounter_id="bad-provenance",
                sport_id="cricket",
                match_id=match_id,
                involved_teams=["mumbai-xi", "chennai-xi"],
                timestamp_seconds=100,
                is_curated_manual_timestamp=True,
                timestamp_origin="automatic_detected",
            )

        # Create multiple valid encounters (including one without rivalry history & one automatic timestamp)
        enc_late = self.mgmt.create_encounter(
            EncounterCreateRequest(
                encounter_id="enc-late",
                match_id=match_id,
                involved_teams=["mumbai-xi", "chennai-xi"],
                involved_players=["rohan", "vikram"],
                timestamp_label="20:00",
                related_incident_ids=["inc-cric-2025-dispute"],
                source_ids=["src-press-2025"],
                timestamp_origin="manual_curated",
            )
        )
        self.assertEqual(enc_late.encounter.curation_status, "pending")
        self.assertTrue(enc_late.encounter.is_curated_manual_timestamp)

        enc_ordinary = self.mgmt.create_encounter(
            EncounterCreateRequest(
                encounter_id="enc-ordinary",
                match_id=match_id,
                involved_teams=["mumbai-xi", "delhi-xi"],
                involved_players=["rohan", "kabir"],
                timestamp_label="08:00",
                timestamp_origin="automatic_detected",
            )
        )
        self.assertFalse(enc_ordinary.encounter.is_curated_manual_timestamp)
        self.assertEqual(enc_ordinary.encounter.timestamp_origin, "automatic_detected")
        self.assertFalse(enc_ordinary.validation.has_rivalry_history)
        self.assertIsNotNone(enc_ordinary.encounter.no_story_reason)

        # Duplicate detection within +/-15s for same participants
        with self.assertRaises(ConflictError):
            self.mgmt.create_encounter(
                EncounterCreateRequest(
                    match_id=match_id,
                    involved_teams=["mumbai-xi", "chennai-xi"],
                    involved_players=["rohan", "vikram"],
                    timestamp_label="20:10",
                )
            )

        # Same participants at distinct timestamp later in the same match IS allowed
        enc_third = self.mgmt.create_encounter(
            EncounterCreateRequest(
                encounter_id="enc-rematch-moment",
                match_id=match_id,
                involved_teams=["mumbai-xi", "chennai-xi"],
                involved_players=["rohan", "vikram"],
                timestamp_label="25:00",
                related_incident_ids=["inc-cric-2025-dispute"],
            )
        )
        self.assertEqual(enc_third.encounter.curation_status, "pending")

        # Before approval, NONE appear on Phase 5 timeline
        timeline_before = self.matcher.get_match_encounters_timeline(
            match_id, use_gemini_story=False
        )
        self.assertEqual(timeline_before.total_encounters, 0)

        # Approve first two, reject third
        self.mgmt.review_encounter("enc-late", action="approve", review_notes="Verified timestamp.")
        self.mgmt.review_encounter("enc-ordinary", action="approve", review_notes="No rivalry history.")
        self.mgmt.review_encounter("enc-rematch-moment", action="reject", review_notes="Duplicate narrative beat.")

        # Rejected encounter cannot be approved afterward
        with self.assertRaises(ValueError):
            self.mgmt.review_encounter("enc-rematch-moment", action="approve")

        # Phase 5 timeline now returns ONLY the 2 approved encounters sorted chronologically (480s then 1200s)
        timeline_after = self.matcher.get_match_encounters_timeline(
            match_id, use_gemini_story=False
        )
        self.assertEqual(timeline_after.total_encounters, 2)
        self.assertEqual(
            [e.encounter_id for e in timeline_after.encounters],
            ["enc-ordinary", "enc-late"],
        )
        self.assertFalse(timeline_after.encounters[0].show_card)
        self.assertEqual(timeline_after.encounters[0].timestamp_origin, "automatic_detected")
        self.assertTrue(timeline_after.encounters[1].show_card)
        self.assertEqual(timeline_after.encounters[1].timestamp_origin, "manual_curated")

    def test_story_cache_invalidation_when_incidents_added_or_updated(self) -> None:
        t = self.mgmt.create_tournament(
            TournamentCreateRequest(sport_id="cricket", name="Masters Cup", season="2026")
        )
        m = self.mgmt.create_match(
            MatchCreateRequest(
                tournament_id=t.tournament_id,
                match_label="Final",
                team_ids=["mumbai-xi", "chennai-xi"],
                duration_seconds=3600,
            )
        )
        self.mgmt.create_encounter(
            EncounterCreateRequest(
                encounter_id="enc-final-1",
                match_id=m.match.match_id,
                involved_teams=["mumbai-xi", "chennai-xi"],
                involved_players=["rohan", "vikram"],
                timestamp_label="10:00",
                related_incident_ids=["inc-cric-2025-dispute"],
            )
        )
        self.mgmt.review_encounter("enc-final-1", action="approve")

        story_v1 = json.dumps(
            {
                "title": "2025 Qualifier Dispute Carryover",
                "sentences": [
                    {
                        "text": "Tensions between Mumbai XI and Chennai XI trace back to their May 2025 qualifier clash, where both teams disagreed over a late boundary call.",
                        "supporting_incident_ids": ["inc-cric-2025-dispute"],
                    },
                    {
                        "text": "Mumbai XI captain Rohan and Chennai XI bowler Vikram reportedly exchanged sharp remarks after that match, carrying unfinished competitive history into this knockout meeting.",
                        "supporting_incident_ids": ["inc-cric-2025-dispute"],
                    },
                ],
            }
        )

        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=story_v1
            )
            first = self.matcher.get_match_encounters_timeline(
                m.match.match_id, use_gemini_story=True
            )
            second = self.matcher.get_match_encounters_timeline(
                m.match.match_id, use_gemini_story=True
            )
            self.assertEqual(mock_client_cls.return_value.models.generate_content.call_count, 1)
            self.assertEqual(first.encounters[0].story_card.title, "2025 Qualifier Dispute Carryover")
            self.assertEqual(second.encounters[0].story_card.title, "2025 Qualifier Dispute Carryover")

        # Now add an incident via Phase 3 ingestion approval wired with cache invalidation
        async def fake_fetcher(url: str) -> dict:
            return {
                "accessible": True,
                "access_status": "fetched",
                "final_url": url,
                "title": "Vikram Pre-Final Remark",
                "publisher": "Daily Pitch",
                "publication_date": "2026-06-01",
                "text": "Chennai XI bowler Vikram said ahead of the final: \"Mumbai XI still owe us an apology from last year.\"",
            }

        ingestion = KnowledgeIngestionService(
            self.settings,
            self.kb,
            fetcher=fake_fetcher,
            on_kb_updated=self.matcher.invalidate_cache,
        )
        extracted_json = json.dumps(
            {
                "incidents": [
                    {
                        "sport_id": "cricket",
                        "sport_name": "Cricket",
                        "sport_category": "traditional_sports",
                        "title": "Vikram Pre-Final Statement on Mumbai XI",
                        "incident_type": "interview_statement",
                        "short_summary": "Chennai XI bowler Vikram stated ahead of the final that Mumbai XI still owed them an apology from last year.",
                        "detailed_context": "Before the 2026 Masters Cup final, Vikram revisited last year's dispute in an interview.",
                        "involved_teams": ["Chennai XI", "Mumbai XI"],
                        "involved_people": ["Vikram"],
                        "incident_date": "2026-06-01",
                        "publication_date": "2026-06-01",
                        "exact_quotation": "Mumbai XI still owe us an apology from last year.",
                        "attribution": "Vikram",
                        "attribution_type": "attributed_claim",
                    }
                ]
            }
        )
        import asyncio

        from app.ingestion_models import SourceIngestionRequest

        with patch("app.ingestion_service.genai.Client") as mock_ing_client:
            mock_ing_client.return_value.models.generate_content.return_value = SimpleNamespace(
                text=extracted_json
            )
            ingest_res = asyncio.run(
                ingestion.ingest_source(
                    SourceIngestionRequest(source_url="https://example.com/vikram-quote")
                )
            )
        cand_id = ingest_res.candidates[0].candidate_id
        approve_res = ingestion.approve_candidate(cand_id)

        # Cache must have been cleared by Phase 3 approval callback
        self.assertEqual(len(self.matcher._encounter_cache), 0)

        # Link the new incident via Phase 6 service and confirm fresh Gemini generation runs
        link_res = self.mgmt.link_incidents_to_encounter(
            "enc-final-1",
            incident_ids=[approve_res.approved_incident_id],
        )
        self.assertIn(approve_res.approved_incident_id, link_res.encounter.related_incident_ids)

        story_v2 = json.dumps(
            {
                "title": "2025 Dispute & Vikram Final Remark",
                "sentences": [
                    {
                        "text": "Rohan and Vikram previously had a heated exchange after a disputed boundary call during the May 2025 qualifier between Mumbai XI and Chennai XI.",
                        "supporting_incident_ids": ["inc-cric-2025-dispute"],
                    },
                    {
                        "text": "Ahead of this 2026 final, Vikram said in an interview that Mumbai XI still owed them an apology from that earlier qualifier.",
                        "supporting_incident_ids": [approve_res.approved_incident_id],
                    },
                ],
            }
        )
        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=story_v2
            )
            refreshed = self.matcher.get_match_encounters_timeline(
                m.match.match_id, use_gemini_story=True
            )
            self.assertEqual(mock_client_cls.return_value.models.generate_content.call_count, 1)
            self.assertEqual(refreshed.encounters[0].story_card.title, "2025 Dispute & Vikram Final Remark")

    def test_management_http_endpoints_end_to_end(self) -> None:
        with (
            patch.object(main_module, "universal_kb", self.kb),
            patch.object(main_module, "encounter_matcher", self.matcher),
            patch.object(main_module, "management_service", self.mgmt),
        ):
            client = TestClient(main_module.app)

            cat_res = client.get("/api/manage/catalog")
            self.assertEqual(cat_res.status_code, 200)
            self.assertEqual(len(cat_res.json()["sports"]), 2)

            t_res = client.post(
                "/api/tournaments",
                json={"sport_id": "cricket", "name": "Champions Trophy", "season": "2026"},
            )
            self.assertEqual(t_res.status_code, 200)
            tid = t_res.json()["tournament_id"]

            m_res = client.post(
                f"/api/tournaments/{tid}/matches",
                json={
                    "match_label": "Semi-Final 1",
                    "team_ids": ["mumbai-xi", "chennai-xi"],
                    "duration_seconds": 3600,
                },
            )
            self.assertEqual(m_res.status_code, 200)
            mid = m_res.json()["match"]["match_id"]

            list_res = client.get(f"/api/tournaments/{tid}/matches")
            self.assertEqual(list_res.status_code, 200)
            self.assertEqual(len(list_res.json()["matches"]), 1)

            enc_res = client.post(
                "/api/manage/encounters",
                json={
                    "match_id": mid,
                    "involved_teams": ["mumbai-xi", "chennai-xi"],
                    "involved_players": ["rohan", "vikram"],
                    "timestamp_label": "15:30",
                    "related_incident_ids": ["inc-cric-2025-dispute"],
                    "source_ids": ["src-press-2025"],
                },
            )
            self.assertEqual(enc_res.status_code, 200)
            enc_id = enc_res.json()["encounter"]["encounter_id"]

            # Pending encounter hidden from Phase 5 endpoint
            tl_pending = client.get(f"/api/matches/{mid}/encounters")
            self.assertEqual(tl_pending.status_code, 200)
            self.assertEqual(tl_pending.json()["total_encounters"], 0)

            # Approve via API -> visible in Phase 5 endpoint
            app_res = client.post(f"/api/manage/encounters/{enc_id}/approve")
            self.assertEqual(app_res.status_code, 200)
            self.assertEqual(app_res.json()["encounter"]["curation_status"], "approved")

            tl_approved = client.get(f"/api/matches/{mid}/encounters")
            self.assertEqual(tl_approved.status_code, 200)
            self.assertEqual(tl_approved.json()["total_encounters"], 1)
            self.assertEqual(tl_approved.json()["encounters"][0]["encounter_id"], enc_id)
            self.assertTrue(tl_approved.json()["encounters"][0]["show_card"])

    def test_bmsd_real_match_pending_and_post_approval_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_copy = Path(tmp) / "knowledge_base"
            shutil.copytree(BACKEND_ROOT / "knowledge_base", kb_copy)

            live_kb = UniversalKnowledgeBaseService(kb_copy)
            live_matcher = EncounterMatchingService(live_kb)
            live_mgmt = TournamentEncounterManagementService(live_kb, live_matcher)

            # Confirm live BMSD match & approved encounter exist in Data Studio
            self.assertIn("bgmi-bmsd-grand-finals", live_kb.tournaments_by_id)
            self.assertIn("bgmi-bmsd-gf-d3-m6", live_kb.matches_by_id)
            bmsd_list = live_mgmt.list_managed_encounters(match_id="bgmi-bmsd-gf-d3-m6")
            self.assertEqual(len(bmsd_list), 1)
            enc = bmsd_list[0].encounter
            self.assertEqual(enc.encounter_id, "enc-bgmi-bmsd-gf-d3-m6-soul-nebula")
            self.assertEqual(enc.curation_status, "approved")
            self.assertEqual(enc.timestamp_seconds, 15399)
            self.assertEqual(enc.end_timestamp_seconds, 15535)
            self.assertEqual(enc.timestamp_origin, "manual_curated")
            self.assertTrue(bmsd_list[0].validation.valid)

            # Approved Phase 8B BMSD encounter appears on Phase 5 timeline with grounded story card
            after = live_matcher.get_match_encounters_timeline(
                "bgmi-bmsd-gf-d3-m6", use_gemini_story=False
            )
            self.assertEqual(after.total_encounters, 1)
            item = after.encounters[0]
            self.assertEqual(item.encounter_id, "enc-bgmi-bmsd-gf-d3-m6-soul-nebula")
            self.assertEqual(item.timestamp_seconds, 15399)
            self.assertEqual(item.end_timestamp_seconds, 15535)
            self.assertEqual(item.timestamp_origin, "manual_curated")
            self.assertTrue(item.show_card)
            self.assertIsNotNone(item.story_card)
            self.assertEqual([t.team_id for t in item.involved_teams], ["team-soul", "nebula"])

            # Original SouL vs Orangutan timeline stays unchanged
            soul_og = live_matcher.get_match_encounters_timeline(
                "bgms-s5-gf-d1-m6", use_gemini_story=False
            )
            self.assertEqual(soul_og.total_encounters, 1)
            self.assertEqual(
                soul_og.encounters[0].encounter_id,
                "enc-bgms-s5-gf-d1-m6-jonny-compound",
            )
            self.assertTrue(soul_og.encounters[0].show_card)


if __name__ == "__main__":
    unittest.main()
