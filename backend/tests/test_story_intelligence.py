import json
import re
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

from pydantic import ValidationError

from app.config import Settings
from app.encounter_matching_service import EncounterMatchingService
from app.main import app
from app.story_intelligence_service import (
    RivalryStoryIntelligenceService,
    sanitize_sources,
    validate_sentence_grounding,
)
from app.universal_kb_service import UniversalKnowledgeBaseService
from app.universal_models import (
    EncounterMatchRequest,
    MatchedIncidentSummary,
    SourceRecord,
    StorySentenceTrace,
)


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


class StoryIntelligenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = UniversalKnowledgeBaseService(BACKEND_ROOT / "knowledge_base")
        self.matcher = EncounterMatchingService(self.kb)
        self.client = TestClient(app)

    def _build_temp_matcher(
        self,
        incidents: list[dict],
        sources: list[dict],
        teams: list[dict] | None = None,
        people: list[dict] | None = None,
        use_gemini: bool = False,
        settings: Settings | None = None,
    ) -> EncounterMatchingService:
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
                    "teams": teams
                    or [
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
                    "people": people
                    or [
                        {"person_id": "player-1", "name": "Player One", "associated_teams": ["team-a"], "sport_id": "cricket"},
                        {"person_id": "player-2", "name": "Player Two", "associated_teams": ["team-b"], "sport_id": "cricket"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (kb_dir / "sources.json").write_text(json.dumps({"sources": sources}), encoding="utf-8")
        (kb_dir / "incidents.json").write_text(json.dumps({"incidents": incidents}), encoding="utf-8")
        (kb_dir / "encounters.json").write_text(json.dumps({"encounters": []}), encoding="utf-8")

        temp_kb = UniversalKnowledgeBaseService(kb_dir)
        intelligence = RivalryStoryIntelligenceService(settings=settings)
        return EncounterMatchingService(temp_kb, story_intelligence=intelligence)

    def test_bgmi_story_intelligence_validation(self) -> None:
        res = self.matcher.match_encounter(
            EncounterMatchRequest(encounter_id="enc-bgms-s5-gf-d1-m6-jonny-compound"),
            use_gemini_story=False,
        )
        self.assertTrue(res.show_card)
        self.assertIsNotNone(res.story_card)
        card = res.story_card
        assert card is not None

        # Target length 40-60 words
        words = count_words(card.short_story)
        self.assertGreaterEqual(words, 40, f"Story too short ({words}): {card.short_story}")
        self.assertLessEqual(words, 60, f"Story too long ({words}): {card.short_story}")

        # Ordinary match metadata excluded from story intelligence included IDs
        assert res.intelligence_diagnostics is not None
        self.assertIn("inc-bgms-s5-match-context", res.intelligence_diagnostics.excluded_incident_ids)
        self.assertNotIn("inc-bgms-s5-match-context", res.intelligence_diagnostics.included_incident_ids)

        # Jonny Compound prioritized; Aaru proposal clearly marked informal, not official agreement
        self.assertIn("Jonny Compound", card.title)
        self.assertIn("informal", card.short_story.lower())
        self.assertIn("not an official", card.short_story.lower())
        self.assertIn("Attributed proposal", card.attribution_label)
        self.assertNotIn("Verified fact", card.attribution_label)

        # Valid YouTube URL preserved as original_external; curated records marked curated_summary without URLs
        urls = [s.url for s in card.sources if s.url]
        self.assertIn("https://www.youtube.com/watch?v=KSiwWjIQy5U", urls)
        for src in card.sources:
            if src.url is None:
                self.assertEqual(src.source_origin, "curated_summary")
                self.assertIn("Curated", src.publisher)
            else:
                self.assertEqual(src.source_origin, "original_external")

        # Every sentence in short_story must trace to valid supporting incident IDs and avoid unsupported causal/location bridging
        self.assertGreaterEqual(len(card.sentence_traceability), 2)
        for trace in card.sentence_traceability:
            self.assertGreaterEqual(len(trace.supporting_incident_ids), 1)
        self.assertNotIn("boiled over", card.short_story.lower())
        self.assertNotIn("responded with", card.short_story.lower())

    def test_ordinary_match_metadata_alone_produces_no_card(self) -> None:
        matcher = self._build_temp_matcher(
            sources=[
                {
                    "source_id": "src-meta",
                    "source_type": "schedule",
                    "publisher": "League Desk",
                    "title": "Round 3 Fixture List",
                    "url": None,
                }
            ],
            incidents=[
                {
                    "incident_id": "inc-meta-only",
                    "title": "Round 3 League Fixture",
                    "sport_id": "cricket",
                    "incident_type": "ordinary_match",
                    "short_summary": "Team Alpha plays Team Beta in Round 3.",
                    "detailed_context": "Routine league fixture with no documented rivalry.",
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-b"],
                    "source_ids": ["src-meta"],
                    "attribution_type": "verified_fact",
                    "verification_status": "Verified fact",
                }
            ],
        )
        res = matcher.match_encounter(
            EncounterMatchRequest(sport_id="cricket", involved_teams=["team-a", "team-b"])
        )
        self.assertFalse(res.show_card)
        self.assertIsNone(res.story_card)
        self.assertIsNotNone(res.intelligence_diagnostics)
        assert res.intelligence_diagnostics is not None
        self.assertFalse(res.intelligence_diagnostics.evidence_sufficient)

    def test_general_commentary_alone_and_bare_social_post_do_not_create_rivalry(self) -> None:
        matcher = self._build_temp_matcher(
            sources=[
                {
                    "source_id": "src-op",
                    "source_type": "article",
                    "publisher": "Sports Blog",
                    "title": "Weekly Matchup Column",
                    "url": None,
                }
            ],
            incidents=[
                {
                    "incident_id": "inc-commentary",
                    "title": "Pundit Matchup Preview",
                    "sport_id": "cricket",
                    "incident_type": "general_commentary",
                    "short_summary": "An analyst noted Team Alpha and Team Beta both look strong.",
                    "detailed_context": "General pre-match commentary with no historical dispute.",
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-b"],
                    "source_ids": ["src-op"],
                    "attribution_type": "attributed_claim",
                    "verification_status": "Attributed claim",
                },
                {
                    "incident_id": "inc-bare-social",
                    "title": "Unexplained Emoji Post",
                    "sport_id": "cricket",
                    "incident_type": "social_media_post",
                    "short_summary": "Team Alpha posted a fire emoji before the game.",
                    "detailed_context": "Short post.",  # Too short/unestablished context
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-b"],
                    "source_ids": ["src-op"],
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                },
            ],
        )
        res = matcher.match_encounter(
            EncounterMatchRequest(sport_id="cricket", involved_teams=["team-a", "team-b"])
        )
        self.assertFalse(res.show_card)
        self.assertIsNone(res.story_card)

    def test_missing_or_invalid_sources_handled_safely(self) -> None:
        sanitized = sanitize_sources(
            [
                SourceRecord(
                    source_id="src-bad-url",
                    source_type="article",
                    publisher="Example",
                    title="Unsafe URL Record",
                    url="javascript:alert(1)",
                ),
                SourceRecord(
                    source_id="src-good-url",
                    source_type="article",
                    publisher="Example",
                    title="Valid URL Record",
                    url="https://example.com/article",
                ),
            ]
        )
        self.assertIsNone(sanitized[0].url)
        self.assertEqual(sanitized[1].url, "https://example.com/article")

        # Incident referencing a missing source_id -> insufficient evidence -> show_card=False
        matcher = self._build_temp_matcher(
            sources=[],
            incidents=[
                {
                    "incident_id": "inc-no-source",
                    "title": "Unsourced Claim",
                    "sport_id": "cricket",
                    "incident_type": "dispute",
                    "short_summary": "Team Alpha and Team Beta reportedly argued.",
                    "detailed_context": "No valid source linked.",
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-b"],
                    "source_ids": ["src-does-not-exist"],
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                }
            ],
        )
        res = matcher.match_encounter(
            EncounterMatchRequest(sport_id="cricket", involved_teams=["team-a", "team-b"])
        )
        self.assertFalse(res.show_card)

    def test_multiple_related_incidents_preserve_chronology_exclude_unrelated_and_fallback_on_gemini_error(self) -> None:
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        matcher = self._build_temp_matcher(
            settings=settings,
            sources=[
                {
                    "source_id": "src-1",
                    "source_type": "interview",
                    "publisher": "Cricket Wire",
                    "title": "Post-Match Press Conference",
                    "url": "https://example.com/press",
                    "publication_date": "2026-03-01",
                },
                {
                    "source_id": "src-2",
                    "source_type": "match_report",
                    "publisher": "Tournament Log",
                    "title": "Semi-Final Scorecard",
                    "url": None,
                    "publication_date": "2026-04-15",
                },
            ],
            incidents=[
                {
                    "incident_id": "inc-later",
                    "title": "Semi-Final On-Field Exchange",
                    "sport_id": "cricket",
                    "incident_type": "match_confrontation",
                    "short_summary": "Player One and Player Two exchanged words after the decisive final-over dismissal in the semi-final.",
                    "detailed_context": "Both sides clashed in a tight knockout finish on April 15.",
                    "involved_people": ["player-1", "player-2"],
                    "involved_teams": ["team-a", "team-b"],
                    "incident_date": "2026-04-15",
                    "source_ids": ["src-2"],
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                },
                {
                    "incident_id": "inc-earlier",
                    "title": "Selection Dispute Before Season Opener",
                    "sport_id": "cricket",
                    "incident_type": "dispute",
                    "short_summary": "Team Alpha and Team Beta disputed pitch preparation rules ahead of the March season opener.",
                    "detailed_context": "Earlier tension between Team Alpha and Team Beta began before the opening fixture.",
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-b"],
                    "incident_date": "2026-03-01",
                    "source_ids": ["src-1"],
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                },
                {
                    "incident_id": "inc-unrelated",
                    "title": "Team Alpha vs Team Gamma Rain Delay",
                    "sport_id": "cricket",
                    "incident_type": "dispute",
                    "short_summary": "Team Alpha disagreed with Team Gamma over rain-rule timing.",
                    "detailed_context": "Unrelated matchup involving Team Gamma.",
                    "involved_people": [],
                    "involved_teams": ["team-a", "team-c"],
                    "incident_date": "2026-03-10",
                    "source_ids": ["src-1"],
                    "attribution_type": "reported_event",
                    "verification_status": "Reported event",
                },
            ],
        )

        # Simulate Gemini throwing a runtime failure -> must safely fall back to deterministic composer
        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.side_effect = RuntimeError("Network error")
            res = matcher.match_encounter(
                EncounterMatchRequest(
                    sport_id="cricket",
                    involved_teams=["team-a", "team-b"],
                    involved_players=["player-1", "player-2"],
                ),
                use_gemini_story=True,
            )

        self.assertTrue(res.show_card)
        assert res.intelligence_diagnostics is not None
        self.assertEqual(res.intelligence_diagnostics.story_generation_mode, "deterministic-fallback")
        self.assertNotIn("inc-unrelated", res.relevant_incident_ids)
        # Chronological ordering: earlier incident (2026-03-01) before later incident (2026-04-15)
        self.assertEqual(
            res.intelligence_diagnostics.included_incident_ids[0],
            "inc-earlier",
        )
        assert res.story_card is not None
        words = count_words(res.story_card.short_story)
        self.assertGreaterEqual(words, 40)
        self.assertLessEqual(words, 60)

    def test_grounding_audit_rejects_unsupported_causation_meaning_location_acceptance_and_fake_external_source(self) -> None:
        # 1. Curated summary without URL cannot be labeled original_external
        with self.assertRaises(ValidationError):
            SourceRecord(
                source_id="src-fake-ext",
                source_type="curated_context",
                source_origin="original_external",
                publisher="RivalIQ",
                title="Curated Summary",
                url=None,
            )

        bgmi_incidents = {inc.incident_id: inc for inc in self.kb.incidents}
        allowed = {
            inc.incident_id: MatchedIncidentSummary(
                incident_id=inc.incident_id,
                title=inc.title,
                incident_type=inc.incident_type,
                short_summary=inc.short_summary,
                involved_teams=inc.involved_teams,
                involved_people=inc.involved_people,
                incident_date=inc.incident_date,
                sources=[],
                attribution_type=inc.attribution_type,
                verification_status=inc.verification_status,
                connects_both_sides=True,
                relevance_score=100,
            )
            for inc in self.kb.incidents
            if inc.incident_id != "inc-bgms-s5-match-context"
        }

        # 2. Rejects unsupported causal merging ("boiled over")
        ok_causal, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Tensions boiled over when Atanki eliminated Goblin.",
                    supporting_incident_ids=["inc-atanki-goblin-confrontation"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_causal)

        # 3. Rejects assigning unsupported meaning to social post ("responded with")
        ok_social, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Team SouL responded with the Gunday post.",
                    supporting_incident_ids=["inc-soul-gunday-post"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_social)

        # 4. Rejects describing proposal as accepted/official
        ok_proposal, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Team SouL and Orangutan accepted the proposal as an official agreement.",
                    supporting_incident_ids=["inc-aaru-informal-proposal"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_proposal)

        # 5. Rejects assigning unverified compound location to confrontation without source support
        ok_location, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Atanki eliminated Goblin at Jonny Compound.",
                    supporting_incident_ids=["inc-atanki-goblin-confrontation"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_location)

        # 6. Rejects citing an excluded/unrelated incident ID
        ok_excluded, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="This happened in an unrelated match.",
                    supporting_incident_ids=["inc-unrelated-999"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_excluded)

        # 7. When Gemini returns an offending draft, service rejects it and falls back cleanly
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        matcher = EncounterMatchingService(self.kb, story_intelligence=RivalryStoryIntelligenceService(settings))
        bad_gemini_payload = json.dumps(
            {
                "title": "Jonny Compound Dispute",
                "sentences": [
                    {
                        "text": "SouL responded with Gunday and tensions boiled over when Atanki eliminated Goblin at Jonny Compound.",
                        "supporting_incident_ids": ["inc-soul-gunday-post", "inc-atanki-goblin-confrontation"],
                    }
                ],
            }
        )
        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=bad_gemini_payload
            )
            res = matcher.match_encounter(
                EncounterMatchRequest(encounter_id="enc-bgms-s5-gf-d1-m6-jonny-compound"),
                use_gemini_story=True,
            )
        assert res.intelligence_diagnostics is not None
        self.assertEqual(res.intelligence_diagnostics.story_generation_mode, "deterministic-fallback")
        assert res.story_card is not None
        self.assertNotIn("boiled over", res.story_card.short_story.lower())
        self.assertNotIn("responded with", res.story_card.short_story.lower())

    def test_gemini_story_composition_success_path(self) -> None:
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        intelligence = RivalryStoryIntelligenceService(settings=settings)
        matcher = EncounterMatchingService(self.kb, story_intelligence=intelligence)

        gemini_story = json.dumps(
            {
                "title": "Jonny Compound Territorial Dispute",
                "sentences": [
                    {
                        "text": "Orangutan's Rozhok drop and Team SouL's School/Apartments area centered on a Jonny Compound territorial dispute.",
                        "supporting_incident_ids": ["inc-jonny-compound-dispute"],
                    },
                    {
                        "text": "On livestream, Aaru proposed an informal territorial understanding (not an official agreement).",
                        "supporting_incident_ids": ["inc-aaru-informal-proposal"],
                    },
                    {
                        "text": "Separately, Team SouL posted \"Gunday\", and in a reported Day 1 match confrontation, Orangutan's Atanki eliminated SouL's Goblin.",
                        "supporting_incident_ids": [
                            "inc-soul-gunday-post",
                            "inc-atanki-goblin-confrontation",
                        ],
                    },
                ],
            }
        )

        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=gemini_story
            )
            res = matcher.match_encounter(
                EncounterMatchRequest(encounter_id="enc-bgms-s5-gf-d1-m6-jonny-compound"),
                use_gemini_story=True,
            )

        self.assertTrue(res.show_card)
        assert res.intelligence_diagnostics is not None
        self.assertEqual(res.intelligence_diagnostics.story_generation_mode, "gemini")
        assert res.story_card is not None
        self.assertEqual(res.story_card.title, "Jonny Compound Territorial Dispute")
        words = count_words(res.story_card.short_story)
        self.assertGreaterEqual(words, 40)
        self.assertLessEqual(words, 60)

    def test_grounding_audit_rejects_unsupported_causation_meaning_location_acceptance_and_fake_external_source(self) -> None:
        # 1. Curated summary without URL cannot be labeled original_external
        with self.assertRaises(ValidationError):
            SourceRecord(
                source_id="src-fake-ext",
                source_type="curated_context",
                source_origin="original_external",
                publisher="RivalIQ",
                title="Curated Summary",
                url=None,
            )

        bgmi_incidents = {inc.incident_id: inc for inc in self.kb.incidents}
        allowed = {
            inc.incident_id: MatchedIncidentSummary(
                incident_id=inc.incident_id,
                title=inc.title,
                incident_type=inc.incident_type,
                short_summary=inc.short_summary,
                involved_teams=inc.involved_teams,
                involved_people=inc.involved_people,
                incident_date=inc.incident_date,
                sources=[],
                attribution_type=inc.attribution_type,
                verification_status=inc.verification_status,
                connects_both_sides=True,
                relevance_score=100,
            )
            for inc in self.kb.incidents
            if inc.incident_id != "inc-bgms-s5-match-context"
        }

        # 2. Rejects unsupported causal merging ("boiled over")
        ok_causal, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Tensions boiled over when Atanki eliminated Goblin.",
                    supporting_incident_ids=["inc-atanki-goblin-confrontation"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_causal)

        # 3. Rejects assigning unsupported meaning to social post ("responded with")
        ok_social, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Team SouL responded with the Gunday post.",
                    supporting_incident_ids=["inc-soul-gunday-post"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_social)

        # 4. Rejects describing proposal as accepted/official
        ok_proposal, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Team SouL and Orangutan accepted the proposal as an official agreement.",
                    supporting_incident_ids=["inc-aaru-informal-proposal"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_proposal)

        # 5. Rejects assigning unverified compound location to confrontation without source support
        ok_location, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="Atanki eliminated Goblin at Jonny Compound.",
                    supporting_incident_ids=["inc-atanki-goblin-confrontation"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_location)

        # 6. Rejects citing an excluded/unrelated incident ID
        ok_excluded, _ = validate_sentence_grounding(
            [
                StorySentenceTrace(
                    text="This happened in an unrelated match.",
                    supporting_incident_ids=["inc-unrelated-999"],
                )
            ],
            allowed,
            bgmi_incidents,
        )
        self.assertFalse(ok_excluded)

        # 7. When Gemini returns an offending draft, service rejects it and falls back cleanly
        settings = Settings(
            gemini_api_key="test-key-never-exposed",
            gemini_model="gemini-3.5-flash-lite",
            cors_origins=["http://localhost:5173"],
            knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
            env_file_exists=True,
        )
        matcher = EncounterMatchingService(self.kb, story_intelligence=RivalryStoryIntelligenceService(settings))
        bad_gemini_payload = json.dumps(
            {
                "title": "Jonny Compound Dispute",
                "sentences": [
                    {
                        "text": "SouL responded with Gunday and tensions boiled over when Atanki eliminated Goblin at Jonny Compound.",
                        "supporting_incident_ids": ["inc-soul-gunday-post", "inc-atanki-goblin-confrontation"],
                    }
                ],
            }
        )
        with patch("app.story_intelligence_service.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.models.generate_content.return_value = SimpleNamespace(
                text=bad_gemini_payload
            )
            res = matcher.match_encounter(
                EncounterMatchRequest(encounter_id="enc-bgms-s5-gf-d1-m6-jonny-compound"),
                use_gemini_story=True,
            )
        assert res.intelligence_diagnostics is not None
        self.assertEqual(res.intelligence_diagnostics.story_generation_mode, "deterministic-fallback")
        assert res.story_card is not None
        self.assertNotIn("boiled over", res.story_card.short_story.lower())
        self.assertNotIn("responded with", res.story_card.short_story.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
