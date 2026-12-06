import json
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
from app.main import app
from app.story_intelligence_service import RivalryStoryIntelligenceService
from app.universal_kb_service import UniversalKnowledgeBaseService


class MultiEncounterTimelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _build_temp_fixture(self, settings: Settings | None = None) -> tuple[UniversalKnowledgeBaseService, EncounterMatchingService]:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        kb_dir = Path(self._tmpdir.name)

        (kb_dir / "sports.json").write_text(
            json.dumps({"sports": [{"sport_id": "cricket", "name": "Cricket", "category": "traditional_sports"}]}),
            encoding="utf-8",
        )
        (kb_dir / "teams.json").write_text(
            json.dumps(
                {
                    "teams": [
                        {"team_id": "team-a", "name": "Team Alpha", "sport_id": "cricket"},
                        {"team_id": "team-b", "name": "Team Beta", "sport_id": "cricket"},
                        {"team_id": "team-c", "name": "Team Gamma", "sport_id": "cricket"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (kb_dir / "people.json").write_text(
            json.dumps(
                {
                    "people": [
                        {"person_id": "p1", "name": "Player One", "associated_teams": ["team-a"], "sport_id": "cricket"},
                        {"person_id": "p2", "name": "Player Two", "associated_teams": ["team-b"], "sport_id": "cricket"},
                        {"person_id": "p3", "name": "Player Three", "associated_teams": ["team-c"], "sport_id": "cricket"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (kb_dir / "sources.json").write_text(
            json.dumps(
                {
                    "sources": [
                        {
                            "source_id": "src-cric-1",
                            "source_type": "curated_context",
                            "source_origin": "curated_summary",
                            "publisher": "RivalIQ Curated Context",
                            "title": "Curated Summary: Earlier League Clash",
                            "url": None,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (kb_dir / "incidents.json").write_text(
            json.dumps(
                {
                    "incidents": [
                        {
                            "incident_id": "inc-ab-dispute",
                            "title": "Team Alpha vs Team Beta Pre-Match Dispute",
                            "sport_id": "cricket",
                            "incident_type": "dispute",
                            "short_summary": "Team Alpha and Team Beta had a documented rules dispute during their previous qualifier clash.",
                            "detailed_context": "Player One and Player Two exchanged sharp remarks after the earlier qualifier match.",
                            "involved_people": ["p1", "p2"],
                            "involved_teams": ["team-a", "team-b"],
                            "incident_date": "2026-03-10",
                            "source_ids": ["src-cric-1"],
                            "attribution_type": "reported_event",
                            "verification_status": "Reported event",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        # Intentionally store encounters out of chronological order and include an ordinary no-story encounter + invalid timestamp
        (kb_dir / "encounters.json").write_text(
            json.dumps(
                {
                    "encounters": [
                        {
                            "encounter_id": "enc-3-late",
                            "sport_id": "cricket",
                            "match_id": "cric-match-9",
                            "involved_teams": ["team-a", "team-b"],
                            "involved_players": ["p1", "p2"],
                            "timestamp": "0:05:50",
                            "timestamp_seconds": 350,
                            "timestamp_label": "5:50",
                            "related_incident_ids": ["inc-ab-dispute"],
                        },
                        {
                            "encounter_id": "enc-2-no-history",
                            "sport_id": "cricket",
                            "match_id": "cric-match-9",
                            "involved_teams": ["team-a", "team-c"],
                            "involved_players": ["p1", "p3"],
                            "timestamp": "0:03:40",
                            "timestamp_seconds": 220,
                            "timestamp_label": "3:40",
                            "related_incident_ids": [],
                        },
                        {
                            "encounter_id": "enc-1-early",
                            "sport_id": "cricket",
                            "match_id": "cric-match-9",
                            "involved_teams": ["team-a", "team-b"],
                            "involved_players": ["p1", "p2"],
                            "timestamp": "0:01:40",
                            "timestamp_seconds": 100,
                            "timestamp_label": "1:40",
                            "related_incident_ids": ["inc-ab-dispute"],
                        },
                        {
                            "encounter_id": "enc-missing-ts",
                            "sport_id": "cricket",
                            "match_id": "cric-match-9",
                            "involved_teams": ["team-b", "team-c"],
                            "involved_players": [],
                            "timestamp": None,
                            "timestamp_seconds": None,
                            "related_incident_ids": [],
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        (kb_dir / "matches.json").write_text(
            json.dumps(
                {
                    "matches": [
                        {
                            "match_id": "cric-match-9",
                            "tournament": "Sample Cricket Cup",
                            "video": {"segment_start_seconds": 60, "segment_end_seconds": 400},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        kb = UniversalKnowledgeBaseService(kb_dir)
        matcher = EncounterMatchingService(
            kb, story_intelligence=RivalryStoryIntelligenceService(settings=settings)
        )
        return kb, matcher

    def test_multiple_encounters_sorted_and_gated_with_cache(self) -> None:
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        kb, matcher = self._build_temp_fixture(settings=settings)

        gemini_story = json.dumps(
            {
                "title": "Alpha vs Beta Qualifier History",
                "sentences": [
                    {
                        "text": "Team Alpha and Team Beta carry documented tension from an earlier March qualifier dispute.",
                        "supporting_incident_ids": ["inc-ab-dispute"],
                    },
                    {
                        "text": "Player One and Player Two previously exchanged remarks after that earlier league clash.",
                        "supporting_incident_ids": ["inc-ab-dispute"],
                    },
                ],
            }
        )

        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=gemini_story
            )
            first_call = matcher.get_match_encounters_timeline("cric-match-9", use_gemini_story=True)
            second_call = matcher.get_match_encounters_timeline("cric-match-9", use_gemini_story=True)
            call_count = mock_client_cls.return_value.models.generate_content.call_count

        # Ordered chronologically (100, 220, 350, then None)
        self.assertEqual(
            [e.encounter_id for e in first_call.encounters],
            ["enc-1-early", "enc-2-no-history", "enc-3-late", "enc-missing-ts"],
        )
        # Encounter 1 & 3 have story cards; Encounter 2 (Alpha vs Gamma) & missing-ts have show_card=False
        self.assertTrue(first_call.encounters[0].show_card)
        self.assertFalse(first_call.encounters[1].show_card)
        self.assertIsNone(first_call.encounters[1].story_card)
        self.assertTrue(first_call.encounters[2].show_card)
        self.assertFalse(first_call.encounters[3].show_card)

        # Cached across repeated calls -> Gemini invoked once per unique story encounter (2, not 4!)
        self.assertEqual(call_count, 2)
        self.assertEqual(second_call.total_encounters, 4)

        # Cache invalidates when KB reloads
        kb.reload()
        self.assertEqual(kb.version, 1)

    def test_bgmi_match_encounters_api_and_missing_match_handling(self) -> None:
        res = self.client.get("/api/matches/bgms-s5-gf-d1-m6/encounters")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["match_id"], "bgms-s5-gf-d1-m6")
        self.assertEqual(body["total_encounters"], 1)
        self.assertEqual(body["segment_start_seconds"], 17596)
        self.assertEqual(body["segment_end_seconds"], 17874)

        enc = body["encounters"][0]
        self.assertEqual(enc["encounter_id"], "enc-bgms-s5-gf-d1-m6-jonny-compound")
        self.assertEqual(enc["timestamp_seconds"], 17596)
        self.assertEqual(enc["end_timestamp_seconds"], 17874)
        self.assertTrue(enc["show_card"])
        self.assertIsNotNone(enc["story_card"])

        # Preserves single-encounter endpoint
        single = self.client.get("/api/encounters/enc-bgms-s5-gf-d1-m6-jonny-compound/backstory")
        self.assertEqual(single.status_code, 200)
        self.assertTrue(single.json()["show_card"])

        # Missing match returns clean empty timeline without crashing
        missing = self.client.get("/api/matches/unknown-match-xyz/encounters")
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(missing.json()["total_encounters"], 0)
        self.assertEqual(missing.json()["encounters"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
