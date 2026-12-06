import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import IncidentRecord


class UniversalKBTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = UniversalKnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        self.client = TestClient(app)

    def test_loads_bgmi_universal_records(self) -> None:
        self.assertEqual(len(self.kb.sports), 2)
        self.assertEqual([s.sport_id for s in self.kb.sports], ["bgmi", "cricket"])
        self.assertEqual(len(self.kb.teams), 11)
        self.assertIn("team-soul", self.kb.teams_by_id)
        self.assertIn("orangutan", self.kb.teams_by_id)
        self.assertIn("team-ipl-mi", self.kb.teams_by_id)
        self.assertEqual(len(self.kb.people), 21)
        self.assertEqual(len(self.kb.sources), 38)
        self.assertEqual(len(self.kb.incidents), 15)
        self.assertEqual(len(self.kb.encounters), 6)

    def test_prevents_attributed_claim_labeled_as_verified_fact(self) -> None:
        with self.assertRaises(ValidationError):
            IncidentRecord(
                incident_id="inc-invalid",
                title="Invalid Claim Labeling",
                sport_id="bgmi",
                incident_type="livestream_statement",
                short_summary="Attributed stream claim",
                detailed_context="Should fail validation if labeled Verified fact.",
                involved_people=["aaru"],
                involved_teams=["orangutan"],
                incident_date=None,
                source_ids=["src-aaru-livestream"],
                attribution_type="attributed_claim",
                verification_status="Verified fact",
            )

    def test_retrieve_incidents_involving_soul_and_orangutan(self) -> None:
        incidents = self.kb.get_incidents(team_ids=["team-soul", "orangutan"])
        self.assertEqual(len(incidents), 6)

        by_alias = self.kb.get_incidents(team_ids=["SouL", "OG"])
        self.assertEqual(len(by_alias), 6)

        res = self.client.get("/api/kb/incidents?team_ids=team-soul,orangutan")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["count"], 6)

    def test_retrieve_incidents_involving_aaru_and_preserve_attributions(self) -> None:
        aaru_incidents = self.kb.get_incidents(person_id="aaru")
        self.assertEqual(len(aaru_incidents), 2)

        statuses = {item.incident.incident_id: item.incident.verification_status for item in aaru_incidents}
        self.assertEqual(statuses["inc-aaru-livestream-perspective"], "Attributed claim")
        self.assertEqual(statuses["inc-aaru-informal-proposal"], "Attributed proposal")

        res = self.client.get("/api/kb/incidents?person_id=aaru")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["count"], 2)

    def test_retrieve_incidents_by_sport_id_and_encounter(self) -> None:
        bgmi_incidents = self.kb.get_incidents(sport_id="bgmi")
        self.assertEqual(len(bgmi_incidents), 11)

        enc_res = self.client.get("/api/kb/encounters?match_id=bgms-s5-gf-d1-m6")
        self.assertEqual(enc_res.status_code, 200)
        encounters = enc_res.json()
        self.assertEqual(len(encounters), 1)
        self.assertEqual(encounters[0]["encounter"]["sport_id"], "bgmi")
        self.assertEqual(len(encounters[0]["related_incidents"]), 6)

        # Verify YouTube source URL preserved accurately
        broadcast_sources = [
            src
            for inc in encounters[0]["related_incidents"]
            for src in inc["sources"]
            if src["source_id"] == "src-bgms-s5-broadcast-video"
        ]
        self.assertGreaterEqual(len(broadcast_sources), 1)
        self.assertEqual(
            broadcast_sources[0]["url"],
            "https://www.youtube.com/watch?v=KSiwWjIQy5U",
        )

    def test_unknown_entities_return_empty_without_inventing_data(self) -> None:
        self.assertEqual(self.kb.get_incidents(team_id="unknown-team"), [])
        self.assertEqual(self.kb.get_incidents(team_ids=["team-soul", "unknown-team"]), [])
        self.assertEqual(self.kb.get_incidents(person_id="unknown-player"), [])
        self.assertEqual(self.kb.get_incidents(sport_id="chess"), [])

        res = self.client.get("/api/kb/incidents?team_id=nonexistent-team")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["count"], 0)
        self.assertEqual(res.json()["incidents"], [])

    def test_kb_integrity_no_duplicates_and_safeguards(self) -> None:
        # 1. Zero duplicate IDs across every collection
        self.assertEqual(len(self.kb.sports), len(self.kb.sports_by_id))
        self.assertEqual(len(self.kb.teams), len(self.kb.teams_by_id))
        self.assertEqual(len(self.kb.people), len(self.kb.people_by_id))
        self.assertEqual(len(self.kb.sources), len(self.kb.sources_by_id))
        self.assertEqual(len(self.kb.incidents), len(self.kb.incidents_by_id))
        self.assertEqual(len({e.encounter_id for e in self.kb.encounters}), len(self.kb.encounters))

        # 2. Referential integrity across teams, people, incidents, sources, and encounters
        for team in self.kb.teams:
            self.assertIn(team.sport_id, self.kb.sports_by_id)

        for person in self.kb.people:
            if person.sport_id:
                self.assertIn(person.sport_id, self.kb.sports_by_id)
            for tid in person.associated_teams:
                self.assertIn(tid, self.kb.teams_by_id)

        for src in self.kb.sources:
            if src.source_origin == "original_external":
                self.assertTrue(src.url and src.url.startswith("http"))

        for inc in self.kb.incidents:
            self.assertIn(inc.sport_id, self.kb.sports_by_id)
            self.assertGreaterEqual(len(inc.source_ids), 1)
            for sid in inc.source_ids:
                self.assertIn(sid, self.kb.sources_by_id)
            for tid in inc.involved_teams:
                self.assertIn(tid, self.kb.teams_by_id)
            for pid in inc.involved_people:
                self.assertIn(pid, self.kb.people_by_id)

        # 3. Sid verified in Phase 8B; unverified hector excluded; Attanki folded into atanki aliases
        self.assertIn("sid", self.kb.people_by_id)
        self.assertNotIn("hector", self.kb.people_by_id)
        self.assertEqual(self.kb.resolve_person_id("Attanki"), "atanki")

        # 4. All 3 BGMI encounters & exact timestamps preserved and approved in Phase 8B
        enc_by_id = {e.encounter_id: e for e in self.kb.encounters}
        self.assertEqual(enc_by_id["enc-bgms-s5-gf-d1-m6-jonny-compound"].timestamp_seconds, 17596)
        self.assertEqual(enc_by_id["enc-bgms-s5-gf-d1-m6-jonny-compound"].end_timestamp_seconds, 17874)
        self.assertEqual(enc_by_id["enc-bgms-s5-gf-d1-m6-jonny-compound"].curation_status, "approved")
        self.assertEqual(enc_by_id["enc-bgmi-bmsd-gf-d3-m6-soul-nebula"].timestamp_seconds, 15399)
        self.assertEqual(enc_by_id["enc-bgmi-bmsd-gf-d3-m6-soul-nebula"].end_timestamp_seconds, 15535)
        self.assertEqual(enc_by_id["enc-bgmi-bmsd-gf-d3-m6-soul-nebula"].curation_status, "approved")
        self.assertEqual(enc_by_id["enc-bgmi-miramar-pecado-rntx-vasista-1183"].timestamp_seconds, 1123)
        self.assertEqual(enc_by_id["enc-bgmi-miramar-pecado-rntx-vasista-1183"].end_timestamp_seconds, 1330)
        self.assertEqual(enc_by_id["enc-bgmi-miramar-pecado-rntx-vasista-1183"].curation_status, "approved")

        # 5. SouL vs Nebula & RNTX vs Vasista generate verified, attributed 40-60 word story cards in Phase 8B
        nebula_match = self.client.post(
            "/api/encounters/match",
            json={"encounter_id": "enc-bgmi-bmsd-gf-d3-m6-soul-nebula"},
        )
        self.assertEqual(nebula_match.status_code, 200)
        self.assertTrue(nebula_match.json()["show_card"])
        nebula_words = len(nebula_match.json()["story_card"]["short_story"].split())
        self.assertGreaterEqual(nebula_words, 40)
        self.assertLessEqual(nebula_words, 60)

        rntx_match = self.client.post(
            "/api/encounters/match",
            json={"encounter_id": "enc-bgmi-miramar-pecado-rntx-vasista-1183"},
        )
        self.assertEqual(rntx_match.status_code, 200)
        self.assertTrue(rntx_match.json()["show_card"])
        rntx_words = len(rntx_match.json()["story_card"]["short_story"].split())
        self.assertGreaterEqual(rntx_words, 40)
        self.assertLessEqual(rntx_words, 60)

        # 6. Consolidated multi-sport retrieval works for BGMI and Cricket (both International + IPL)
        self.assertEqual(len(self.kb.get_incidents(sport_id="cricket")), 4)
        self.assertEqual(len(self.kb.get_incidents(person_id="virat-kohli")), 3)
        # Old/removed sport IDs must never retrieve unrelated records
        self.assertEqual(self.kb.get_incidents(sport_id="football"), [])
        self.assertEqual(self.kb.get_incidents(sport_id="international-cricket"), [])
        self.assertEqual(self.kb.get_incidents(sport_id="ipl"), [])
        self.assertEqual(self.kb.get_incidents(sport_id="dota2"), [])
        self.assertNotIn("n0tail", self.kb.people_by_id)
        self.assertNotIn("fly", self.kb.people_by_id)
        self.assertNotIn("team-dota-og", self.kb.teams_by_id)
        self.assertNotIn("team-dota-eg", self.kb.teams_by_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
