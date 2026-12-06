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

import app.main as main_module
from app.config import Settings
from app.encounter_matching_service import EncounterMatchingService
from app.gemini_service import CompanionAIService
from app.knowledge_service import KnowledgeBaseService
from app.main import app
from app.management_service import TournamentEncounterManagementService
from app.universal_kb_service import UniversalKnowledgeBaseService


class UniversalSportsRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _unconfigured_settings(self, kb_dir: Path) -> Settings:
        return Settings(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=kb_dir,
            env_file_exists=False,
        )

    def test_catalog_returns_two_sports_and_preserves_bgmi_and_cricket(self) -> None:
        res = self.client.get("/api/manage/catalog")
        self.assertEqual(res.status_code, 200)
        cat = res.json()

        sport_ids = [s["sport_id"] for s in cat["sports"]]
        self.assertEqual(sport_ids, ["bgmi", "cricket"])
        self.assertNotIn("football", sport_ids)
        self.assertNotIn("dota2", sport_ids)
        self.assertNotIn("ipl", sport_ids)
        self.assertNotIn("international-cricket", sport_ids)

        # Active sports contain verified real matches (no Football or placeholder matches)
        match_sports = {m.get("sport_id") for m in cat["matches"] if m.get("sport_id")}
        self.assertEqual(match_sports, {"bgmi", "cricket"})
        match_ids = {m["match_id"] for m in cat["matches"]}
        self.assertNotIn("wc-2022-qf-ned-arg-postmatch", match_ids)
        self.assertTrue(
            {
                "bgms-s5-gf-d1-m6",
                "bgmi-bmsd-gf-d3-m6",
                "bgmi-miramar-pecado-rntx-vasista",
                "bgt-2024-test4-aus-ind",
                "ipl-2023-m43-rcb-lsg",
                "ipl-2014-m27-mi-rcb",
            }.issubset(match_ids)
        )

        # Preserve all 3 BGMI matches & timestamps
        matches_by_id = {m["match_id"]: m for m in cat["matches"]}
        self.assertEqual(matches_by_id["bgms-s5-gf-d1-m6"]["video"]["segment_start_seconds"], 17596)
        self.assertEqual(matches_by_id["bgms-s5-gf-d1-m6"]["video"]["segment_end_seconds"], 17874)
        self.assertEqual(matches_by_id["bgmi-bmsd-gf-d3-m6"]["video"]["segment_start_seconds"], 15399)
        self.assertEqual(matches_by_id["bgmi-bmsd-gf-d3-m6"]["video"]["segment_end_seconds"], 15535)
        self.assertEqual(matches_by_id["bgmi-miramar-pecado-rntx-vasista"]["video"]["segment_start_seconds"], 1123)
        self.assertEqual(matches_by_id["bgmi-miramar-pecado-rntx-vasista"]["video"]["segment_end_seconds"], 1330)

        self.assertEqual(self.client.get("/api/matches/bgms-s5-gf-d1-m6/encounters").json()["total_encounters"], 1)
        self.assertEqual(self.client.get("/api/matches/bgmi-bmsd-gf-d3-m6/encounters").json()["total_encounters"], 1)
        self.assertEqual(self.client.get("/api/matches/bgmi-miramar-pecado-rntx-vasista/encounters").json()["total_encounters"], 1)

        # Backstory stories endpoint synthesizes Universal KB incidents for newly approved matches
        nebula_stories = self.client.get("/api/stories?match_id=bgmi-bmsd-gf-d3-m6").json()
        self.assertEqual(len(nebula_stories["stories"]), 3)
        rntx_stories = self.client.get("/api/stories?match_id=bgmi-miramar-pecado-rntx-vasista").json()
        self.assertEqual(len(rntx_stories["stories"]), 2)

    def test_consolidated_cricket_qa_and_removed_sport_rejection(self) -> None:
        kb_dir = BACKEND_ROOT / "knowledge_base"
        topics = [
            # Both international and IPL questions resolve cleanly under consolidated sport_id='cricket'
            ("Why did Virat Kohli do the notebook celebration against Kesrick Williams?", "cricket", "Verified fact", "Kohli"),
            ("What happened between Virat Kohli, Gautam Gambhir, and Naveen-ul-Haq in IPL 2023?", "cricket", "Verified fact", "Gambhir"),
            ("Why did Virat Kohli get fined against Sam Konstas?", "cricket", "Verified fact", "Konstas"),
        ]
        with patch("app.main.get_settings", return_value=self._unconfigured_settings(kb_dir)):
            for question, sport_id, expected_status, expected_term in topics:
                res = self.client.post(
                    "/api/chat",
                    json={"question": question, "match_id": None, "sport_id": sport_id},
                )
                self.assertEqual(res.status_code, 200)
                body = res.json()
                self.assertTrue(body["grounded"])
                self.assertIn(expected_status, body["classification"])
                self.assertIn(expected_term.lower(), body["answer"].lower())
                self.assertGreaterEqual(len(body["sources"]), 1)
                self.assertTrue(any(s.get("url") for s in body["sources"]))

            # Old / removed sport IDs must never retrieve records
            for old_sport in ("football", "dota2", "ipl", "international-cricket"):
                res = self.client.post(
                    "/api/chat",
                    json={"question": "Why did Virat Kohli clash with Sam Konstas or Messi with Weghorst?", "match_id": None, "sport_id": old_sport},
                )
                self.assertEqual(res.status_code, 200)
                self.assertIn("not available", res.json()["answer"].lower())
                self.assertEqual(res.json()["sources"], [])

    def test_cricket_qa_gemini_mode_with_mocked_client(self) -> None:
        kb_dir = BACKEND_ROOT / "knowledge_base"
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=kb_dir,
            env_file_exists=True,
        )
        kb = KnowledgeBaseService(kb_dir)
        ukb = UniversalKnowledgeBaseService(kb_dir)
        ai = CompanionAIService(settings, kb, universal_kb=ukb)

        fake_json = json.dumps(
            {
                "information_available": True,
                "unavailable_message": "",
                "backstory": "Virat Kohli walked across the pitch at the end of the 10th over in Melbourne on Dec 26, 2024.",
                "what_happened": "Kohli bumped shoulders with Australian debutant Sam Konstas and accepted an ICC Article 2.12 sanction.",
                "why_it_matters": "The ICC fined Kohli 20% of his match fee and added one demerit point.",
                "the_bigger_picture": "Konstas scored 60 off 65 balls and played down the clash afterward.",
                "sources_and_confidence": "Verified fact from the ICC official release and The Guardian.",
                "used_story_ids": ["inc-cricket-kohli-konstas-boxing-day"],
                "classification": "Verified fact",
            }
        )
        with patch("app.gemini_service.genai.Client") as mock_client:
            mock_client.return_value.models.generate_content.return_value = SimpleNamespace(text=fake_json)
            res = asyncio.run(
                ai.answer_question(
                    "Why did Virat Kohli get fined against Sam Konstas?",
                    match_id=None,
                    sport_id="cricket",
                )
            )
        self.assertEqual(res.mode, "gemini")
        self.assertTrue(res.grounded)
        self.assertTrue(any(s.url and "icc-cricket.com" in s.url for s in res.sources))

    def test_data_studio_dynamic_encounter_creation_and_approval_for_consolidated_cricket(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_kb_dir = Path(tmpdir) / "knowledge_base"
            shutil.copytree(BACKEND_ROOT / "knowledge_base", temp_kb_dir)

            temp_kb = KnowledgeBaseService(temp_kb_dir)
            temp_ukb = UniversalKnowledgeBaseService(temp_kb_dir)
            temp_matcher = EncounterMatchingService(temp_ukb)
            temp_mgmt = TournamentEncounterManagementService(
                temp_ukb, temp_matcher, on_kb_updated=temp_kb.reload
            )

            with (
                patch.object(main_module, "knowledge_base", temp_kb),
                patch.object(main_module, "universal_kb", temp_ukb),
                patch.object(main_module, "encounter_matcher", temp_matcher),
                patch.object(main_module, "management_service", temp_mgmt),
            ):
                client = TestClient(app)

                t_res = client.post(
                    "/api/tournaments",
                    json={
                        "tournament_id": "ipl-synthetic-test",
                        "sport_id": "cricket",
                        "name": "IPL 2023 Synthetic Test",
                        "season": "2023",
                        "stage": "League Stage",
                    },
                )
                self.assertEqual(t_res.status_code, 200)

                m_res = client.post(
                    "/api/tournaments/ipl-synthetic-test/matches",
                    json={
                        "match_id": "ipl-synthetic-match",
                        "match_label": "LSG vs RCB · Lucknow",
                        "team_ids": ["team-ipl-rcb", "team-ipl-lsg"],
                        "video_provider": "youtube",
                        "video_id": "testIplVid",
                        "segment_start_seconds": 100,
                        "segment_end_seconds": 300,
                    },
                )
                self.assertEqual(m_res.status_code, 200)

                e_res = client.post(
                    "/api/manage/encounters",
                    json={
                        "match_id": "ipl-synthetic-match",
                        "sport_id": "cricket",
                        "involved_teams": ["team-ipl-rcb", "team-ipl-lsg"],
                        "timestamp_label": "02:00",
                        "end_timestamp_label": "04:00",
                        "timestamp_origin": "manual_curated",
                        "related_incident_ids": ["inc-ipl-2023-kohli-gambhir-naveen"],
                        "source_ids": ["src-ie-ipl2023"],
                    },
                )
                self.assertEqual(e_res.status_code, 200)
                enc_id = e_res.json()["encounter"]["encounter_id"]
                self.assertEqual(e_res.json()["encounter"]["curation_status"], "pending")

                before = client.get("/api/matches/ipl-synthetic-match/encounters").json()
                self.assertEqual(before["total_encounters"], 0)

                app_res = client.post(f"/api/manage/encounters/{enc_id}/approve")
                self.assertEqual(app_res.status_code, 200)

                after = client.get("/api/matches/ipl-synthetic-match/encounters").json()
                self.assertEqual(after["total_encounters"], 1)
                self.assertTrue(after["encounters"][0]["show_card"])
                self.assertTrue(after["encounters"][0]["story_card"]["sources"][0]["url"])

    def test_phase8a_cricket_verification_and_football_removal(self) -> None:
        # 1. Verified Cricket Kohli-Konstas encounter is approved & published with 0:02-0:21 bounds,
        #    while Football encounters remain absent from the active KB
        pending_res = self.client.get("/api/manage/encounters?curation_status=pending")
        self.assertEqual(pending_res.status_code, 200)
        pending_by_id = {
            item["encounter"]["encounter_id"]: item["encounter"]
            for item in pending_res.json()
        }
        self.assertNotIn("enc-football-2022-wc-messi-weghorst", pending_by_id)

        tl_res = self.client.get("/api/matches/bgt-2024-test4-aus-ind/encounters")
        self.assertEqual(tl_res.status_code, 200)
        tl = tl_res.json()
        self.assertEqual(tl["total_encounters"], 1)
        kohli_konstas = tl["encounters"][0]
        self.assertEqual(kohli_konstas["encounter_id"], "enc-cricket-2024-bgt-kohli-konstas")
        self.assertEqual(kohli_konstas["curation_status"], "approved")
        self.assertEqual(kohli_konstas["timestamp_seconds"], 2)
        self.assertEqual(kohli_konstas["end_timestamp_seconds"], 21)
        self.assertTrue(kohli_konstas["show_card"])
        kk_words = len(kohli_konstas["story_card"]["short_story"].split())
        self.assertGreaterEqual(kk_words, 40)
        self.assertLessEqual(kk_words, 60)

        kk_stories = self.client.get("/api/stories?match_id=bgt-2024-test4-aus-ind").json()
        self.assertEqual(len(kk_stories["stories"]), 1)
        self.assertEqual(len(kk_stories["suggested_questions"]), 3)

        # 2. Encounter matching keeps multi-team players (Virat Kohli) scoped to AUS vs IND without bleeding IND vs WI or RCB vs LSG
        cricket_match = self.client.post(
            "/api/encounters/match",
            json={"encounter_id": "enc-cricket-2024-bgt-kohli-konstas"},
        )
        self.assertEqual(cricket_match.status_code, 200)
        cricket_body = cricket_match.json()
        self.assertTrue(cricket_body["show_card"])
        self.assertEqual(cricket_body["relevant_incident_ids"], ["inc-cricket-kohli-konstas-boxing-day"])

        # 3. Unverified-video Cricket incidents preserve verified dates & sources cleanly without placeholder matches
        kb = UniversalKnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        self.assertEqual(kb.incidents_by_id["inc-cricket-kohli-williams-notebook"].incident_date, "2019-12-06")
        self.assertEqual(kb.incidents_by_id["inc-ipl-2023-kohli-gambhir-naveen"].incident_date, "2023-05-01")
        self.assertEqual(kb.incidents_by_id["inc-ipl-2014-starc-pollard-wankhede"].incident_date, "2014-05-06")
        self.assertNotIn("inc-football-haaland-arsenal-stay-humble", kb.incidents_by_id)
        self.assertNotIn("inc-football-messi-weghorst-bobo", kb.incidents_by_id)

    def test_phase8c_ipl_stories_approved_under_cricket(self) -> None:
        for mid, expected_vid, start_s, end_s in [
            ("ipl-2023-m43-rcb-lsg", "Kj6WxGocFrY", 74, 208),
            ("ipl-2014-m27-mi-rcb", "57mwFqwQWTA", 64, 114),
        ]:
            tl_res = self.client.get(f"/api/matches/{mid}/encounters")
            self.assertEqual(tl_res.status_code, 200)
            tl = tl_res.json()
            self.assertEqual(tl["sport_id"], "cricket")
            self.assertEqual(tl["total_encounters"], 1)
            enc = tl["encounters"][0]
            self.assertEqual(enc["curation_status"], "approved")
            self.assertEqual(enc["timestamp_seconds"], start_s)
            self.assertEqual(enc["end_timestamp_seconds"], end_s)
            self.assertTrue(enc["show_card"])
            words = len(enc["story_card"]["short_story"].split())
            self.assertGreaterEqual(words, 40)
            self.assertLessEqual(words, 60)

            sr = self.client.get(f"/api/stories?match_id={mid}").json()
            self.assertGreaterEqual(len(sr["stories"]), 1)
            self.assertEqual(len(sr["suggested_questions"]), 3)

            cat_matches = {m["match_id"]: m for m in self.client.get("/api/manage/catalog").json()["matches"]}
            self.assertEqual(cat_matches[mid]["sport_id"], "cricket")
            self.assertEqual(cat_matches[mid]["video"]["video_id"], expected_vid)


if __name__ == "__main__":
    unittest.main()
