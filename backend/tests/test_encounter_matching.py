import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.encounter_matching_service import EncounterMatchingService
from app.main import app
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import EncounterMatchRequest


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


class EncounterMatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = UniversalKnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        self.matcher = EncounterMatchingService(self.kb)
        self.client = TestClient(app)

    def test_bgmi_stored_encounter_retrieves_full_rivalry_and_story_card(self) -> None:
        res = self.client.get("/api/encounters/enc-bgms-s5-gf-d1-m6-jonny-compound/backstory")
        self.assertEqual(res.status_code, 200)
        body = res.json()

        self.assertTrue(body["show_card"])
        self.assertTrue(body["has_relevant_backstory"])
        self.assertEqual(body["sport_id"], "bgmi")

        ids = body["relevant_incident_ids"]
        self.assertIn("inc-jonny-compound-dispute", ids)
        self.assertIn("inc-aaru-informal-proposal", ids)
        self.assertIn("inc-atanki-goblin-confrontation", ids)
        self.assertIn("inc-aaru-livestream-perspective", ids)
        self.assertIn("inc-soul-gunday-post", ids)

        # Prioritizes substantive both-sides incidents ahead of pure match metadata
        self.assertEqual(ids[-1], "inc-bgms-s5-match-context")
        self.assertTrue(all(m["connects_both_sides"] for m in body["matched_incidents"]))

        card = body["story_card"]
        self.assertIsNotNone(card)
        words = count_words(card["short_story"])
        self.assertGreaterEqual(words, 40, f"short_story too short ({words} words): {card['short_story']}")
        self.assertLessEqual(words, 70, f"short_story too long ({words} words): {card['short_story']}")
        self.assertEqual(card["involved_teams"], ["Team SouL", "Orangutan"])
        self.assertGreaterEqual(len(card["sources"]), 3)
        self.assertIn("Attributed proposal", card["attribution_label"])
        self.assertNotEqual(card["attribution_label"], "Verified fact")

    def test_bgmi_player_only_inline_encounter_matches_via_team_affiliation(self) -> None:
        res = self.client.post(
            "/api/encounters/match",
            json={
                "sport_id": "bgmi",
                "match_id": "bgms-s5-gf-d1-m6",
                "involved_players": ["atanki", "goblin"],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["show_card"])
        self.assertIn("inc-atanki-goblin-confrontation", body["relevant_incident_ids"])
        self.assertIn("inc-jonny-compound-dispute", body["relevant_incident_ids"])
        self.assertEqual(body["matched_incidents"][0]["incident_id"], "inc-atanki-goblin-confrontation")

    def test_unrelated_and_unknown_entities_return_show_card_false(self) -> None:
        # Unknown encounter ID
        missing_enc = self.client.get("/api/encounters/enc-does-not-exist/backstory")
        self.assertEqual(missing_enc.status_code, 200)
        self.assertFalse(missing_enc.json()["show_card"])
        self.assertIsNone(missing_enc.json()["story_card"])

        # Completely unknown teams
        unknown_teams = self.client.post(
            "/api/encounters/match",
            json={
                "sport_id": "bgmi",
                "involved_teams": ["unknown-alpha", "unknown-beta"],
            },
        )
        self.assertEqual(unknown_teams.status_code, 200)
        self.assertFalse(unknown_teams.json()["show_card"])
        self.assertEqual(unknown_teams.json()["relevant_incident_ids"], [])

        # Known team vs unrelated/unknown opponent must NOT leak SouL vs OG incidents
        one_known = self.client.post(
            "/api/encounters/match",
            json={
                "sport_id": "bgmi",
                "involved_teams": ["team-soul", "unrelated-squad"],
            },
        )
        self.assertEqual(one_known.status_code, 200)
        self.assertFalse(one_known.json()["show_card"])
        self.assertEqual(one_known.json()["relevant_incident_ids"], [])

        # Unknown sport
        unknown_sport = self.client.post(
            "/api/encounters/match",
            json={
                "sport_id": "chess",
                "involved_teams": ["team-soul", "orangutan"],
            },
        )
        self.assertEqual(unknown_sport.status_code, 200)
        self.assertFalse(unknown_sport.json()["show_card"])

    def test_universal_matching_with_sample_cricket_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kb_dir = Path(tmpdir)

            (kb_dir / "sports.json").write_text(
                json.dumps(
                    {
                        "sports": [
                            {"sport_id": "cricket", "name": "Cricket", "category": "traditional_sports"}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (kb_dir / "teams.json").write_text(
                json.dumps(
                    {
                        "teams": [
                            {"team_id": "cric-north", "name": "North Strikers", "sport_id": "cricket", "aliases": ["NS"]},
                            {"team_id": "cric-south", "name": "South Royals", "sport_id": "cricket", "aliases": ["SR"]},
                            {"team_id": "cric-east", "name": "East Titans", "sport_id": "cricket", "aliases": ["ET"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (kb_dir / "people.json").write_text(
                json.dumps(
                    {
                        "people": [
                            {"person_id": "bowler-1", "name": "Bowler One", "associated_teams": ["cric-north"], "sport_id": "cricket"},
                            {"person_id": "batter-2", "name": "Batter Two", "associated_teams": ["cric-south"], "sport_id": "cricket"},
                            {"person_id": "batter-3", "name": "Batter Three", "associated_teams": ["cric-east"], "sport_id": "cricket"},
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
                                "source_id": "src-cric-press",
                                "source_type": "interview",
                                "publisher": "Post-Match Broadcast",
                                "title": "Captain Post-Match Press Remarks",
                                "url": None,
                                "publication_date": "2026-04-10",
                            },
                            {
                                "source_id": "src-cric-report",
                                "source_type": "match_report",
                                "publisher": "Tournament Match Log",
                                "title": "League Qualifier Scorecard Summary",
                                "url": None,
                                "publication_date": "2026-04-10",
                            },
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
                                "incident_id": "cric-inc-interview",
                                "title": "Death-Overs Matchup Comments Between North and South",
                                "sport_id": "cricket",
                                "incident_type": "interview_statement",
                                "short_summary": "Bowler One commented on Batter Two's late-innings approach after their previous league clash.",
                                "detailed_context": "In the post-match press conference, Bowler One discussed bowling wide yorkers against Batter Two during high-pressure chases. Both teams met again in the knockout stage.",
                                "involved_people": ["bowler-1", "batter-2"],
                                "involved_teams": ["cric-north", "cric-south"],
                                "incident_date": "2026-04-10",
                                "source_ids": ["src-cric-press"],
                                "attribution_type": "attributed_claim",
                                "verification_status": "Attributed claim",
                            },
                            {
                                "incident_id": "cric-inc-qualifier",
                                "title": "Final-Over Qualifier Confrontation",
                                "sport_id": "cricket",
                                "incident_type": "match_confrontation",
                                "short_summary": "North Strikers defended eight runs against South Royals in the final over of the qualifier.",
                                "detailed_context": "Bowler One conceded a boundary before dismissing Batter Two on the penultimate ball to seal the win.",
                                "involved_people": ["bowler-1", "batter-2"],
                                "involved_teams": ["cric-north", "cric-south"],
                                "incident_date": "2026-04-10",
                                "source_ids": ["src-cric-report"],
                                "attribution_type": "reported_event",
                                "verification_status": "Reported event",
                            },
                            {
                                "incident_id": "cric-inc-ordinary-east",
                                "title": "Routine Group Fixture Metadata",
                                "sport_id": "cricket",
                                "incident_type": "ordinary_match",
                                "short_summary": "South Royals and East Titans played a routine group-stage match.",
                                "detailed_context": "No controversies, banter, or disputes were documented.",
                                "involved_people": ["batter-2", "batter-3"],
                                "involved_teams": ["cric-south", "cric-east"],
                                "incident_date": "2026-04-02",
                                "source_ids": ["src-cric-report"],
                                "attribution_type": "reported_event",
                                "verification_status": "Reported event",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (kb_dir / "encounters.json").write_text(
                json.dumps({"encounters": []}),
                encoding="utf-8",
            )

            cricket_kb = UniversalKnowledgeBaseService(kb_dir)
            cricket_matcher = EncounterMatchingService(cricket_kb)

            # 1. Rivalry encounter (North vs South) -> show_card=True, avoids East Titans incident
            rivalry_match = cricket_matcher.match_encounter(
                EncounterMatchRequest(
                    sport_id="cricket",
                    match_id="cric-final-1",
                    involved_teams=["NS", "SR"],
                    involved_players=["bowler-1", "batter-2"],
                )
            )
            self.assertTrue(rivalry_match.show_card)
            self.assertTrue(rivalry_match.has_relevant_backstory)
            self.assertEqual(
                set(rivalry_match.relevant_incident_ids),
                {"cric-inc-interview", "cric-inc-qualifier"},
            )
            self.assertNotIn("cric-inc-ordinary-east", rivalry_match.relevant_incident_ids)
            self.assertIsNotNone(rivalry_match.story_card)
            words = count_words(rivalry_match.story_card.short_story)
            self.assertGreaterEqual(words, 40)
            self.assertLessEqual(words, 70)
            self.assertEqual(rivalry_match.story_card.incident_date, "2026-04-10")
            self.assertIn("Attributed claim", rivalry_match.story_card.attribution_label)

            # 2. Ordinary match (South vs East) -> show_card=False (does not treat ordinary match as rivalry)
            ordinary_match = cricket_matcher.match_encounter(
                EncounterMatchRequest(
                    sport_id="cricket",
                    match_id="cric-group-4",
                    involved_teams=["cric-south", "cric-east"],
                )
            )
            self.assertFalse(ordinary_match.show_card)
            self.assertFalse(ordinary_match.has_relevant_backstory)
            self.assertIsNone(ordinary_match.story_card)

            # 3. Teams with zero shared history (North vs East) -> show_card=False
            no_history = cricket_matcher.match_encounter(
                EncounterMatchRequest(
                    sport_id="cricket",
                    match_id="cric-group-5",
                    involved_teams=["cric-north", "cric-east"],
                )
            )
            self.assertFalse(no_history.show_card)
            self.assertEqual(no_history.relevant_incident_ids, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
