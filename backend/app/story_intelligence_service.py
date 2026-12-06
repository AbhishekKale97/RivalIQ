import json
import logging
import re
from typing import Optional
from urllib.parse import urlparse

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .config import Settings, get_settings
from .gemini_service import (
    FALLBACK_GEMINI_MODELS,
    RETRYABLE_HTTP_STATUSES,
    _build_candidate_models,
    _sanitize_error,
)
from .universal_models import (
    IncidentRecord,
    MatchedIncidentSummary,
    SourceRecord,
    StoryCardData,
    StoryIntelligenceDiagnostics,
    StoryRelevanceCategory,
    StorySentenceTrace,
    TeamRecord,
)

logger = logging.getLogger("rivaliq.story_intelligence")

ORDINARY_MATCH_TYPES = {"tournament_context", "ordinary_match", "match_metadata"}
GENERAL_COMMENTARY_TYPES = {"general_commentary", "opinion", "commentary"}
ATTRIBUTED_STATEMENT_TYPES = {"livestream_statement", "interview_statement"}
RIVALRY_INCIDENT_TYPES = {
    "territorial_dispute",
    "match_confrontation",
    "dispute",
    "controversy",
    "banter",
    "informal_proposal",
}

UNSUPPORTED_CAUSAL_PATTERNS = (
    r"\bboiled over\b",
    r"\btensions? boiled\b",
    r"\bescalated into\b",
    r"\bresponded with\b",
    r"\bretaliated\b",
    r"\bfired back\b",
    r"\bhit back\b",
    r"\baccepted the proposal\b",
    r"\bofficial agreement\b",
    r"\bformal agreement\b",
    r"\bwas accepted\b",
    r"\bconfirmed agreement\b",
)

STORY_SYSTEM_PROMPT = """You are RivalIQ's Rivalry Story Intelligence Engine.
Your job is to explain documented context behind an encounter concisely and truthfully.

STRICT FACTUAL GROUNDING RULES:
1. Use ONLY facts explicitly written in the supplied incidents. NEVER use outside knowledge.
2. NEVER invent quotes, dates, motives, locations, match events, outcomes, or agreements.
3. Every sentence MUST trace directly to one or more supplied "supporting_incident_ids".
4. If two incidents are independently documented without a proven causal connection (e.g. a social media post or a separate match confrontation), present them as SEPARATE facts (e.g. "Separately, ...")—NEVER use causal/escalation phrases like "boiled over", "responded with", "retaliated", or "escalated into".
5. NEVER assign a location (such as "at Jonny Compound") to an incident unless that incident's own text explicitly confirms that location.
6. NEVER assign an invented meaning or motive to a social media post beyond what the incident text states.
7. Whenever an informal proposal is mentioned, explicitly state it was an informal proposal and NOT an official or accepted agreement.
8. Keep attributed claims attributed (e.g. "on livestream, Aaru proposed...").
9. Write naturally for sports/esports fans in 40 to 60 total words across all sentences.

Return valid JSON:
{
  "title": "Short factual headline (3-8 words)",
  "sentences": [
    {
      "text": "One grounded sentence traced to supporting incident(s).",
      "supporting_incident_ids": ["inc-..."]
    }
  ]
}
"""


def _count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def _split_sentences(text: str) -> list[str]:
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]


def sanitize_sources(sources: list[SourceRecord]) -> list[SourceRecord]:
    """Validates source records, enforces source_origin accuracy, and strips invalid URLs."""
    valid_sources: list[SourceRecord] = []
    for src in sources:
        if not src.title.strip() or not src.publisher.strip():
            continue
        clean_url: Optional[str] = None
        if src.url:
            parsed = urlparse(src.url.strip())
            if parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc):
                clean_url = src.url.strip()
        origin = "original_external" if (clean_url and src.source_origin == "original_external") else "curated_summary"
        valid_sources.append(src.model_copy(update={"url": clean_url, "source_origin": origin}))
    return valid_sources


def classify_incident_relevance(
    incident: IncidentRecord,
    valid_sources: list[SourceRecord],
) -> StoryRelevanceCategory:
    """Classifies an incident into one of the five Phase 4 relevance categories."""
    inc_type = incident.incident_type.strip().lower()

    if inc_type in ORDINARY_MATCH_TYPES:
        return "ordinary_match"

    if not valid_sources or incident.verification_status == "Unverified information":
        return "general_commentary"

    if inc_type in GENERAL_COMMENTARY_TYPES:
        return "general_commentary"

    if inc_type == "social_media_post":
        # Must document concrete text context; if uncontextualized, classify as general_commentary
        context_words = _count_words(incident.detailed_context)
        if context_words >= 8 and incident.short_summary.strip():
            return "social_media_context"
        return "general_commentary"

    if inc_type in ATTRIBUTED_STATEMENT_TYPES:
        if incident.involved_people:
            return "attributed_statement"
        return "general_commentary"

    if inc_type in RIVALRY_INCIDENT_TYPES:
        return "rivalry_incident"

    return "general_commentary"


def _format_subtle_attribution(incidents: list[MatchedIncidentSummary]) -> str:
    statuses: list[str] = []
    for inc in incidents:
        if inc.verification_status not in statuses:
            statuses.append(inc.verification_status)
    return " · ".join(statuses) if statuses else "Reported context"


def validate_sentence_grounding(
    sentences: list[StorySentenceTrace],
    allowed_incidents_by_id: dict[str, MatchedIncidentSummary],
    full_records_by_id: dict[str, IncidentRecord],
) -> tuple[bool, str]:
    """Audits every sentence against its cited incident records to reject unsupported claims."""
    if not sentences:
        return False, "No sentences generated."

    for sent in sentences:
        text_l = sent.text.lower()
        if not sent.supporting_incident_ids:
            return False, f"Sentence lacks supporting_incident_ids: {sent.text}"

        for inc_id in sent.supporting_incident_ids:
            if inc_id not in allowed_incidents_by_id:
                return False, f"Sentence cites excluded or unknown incident '{inc_id}'."

        for pattern in UNSUPPORTED_CAUSAL_PATTERNS:
            if re.search(pattern, text_l):
                # Allow "not an official agreement" negation
                if "agreement" in pattern and re.search(r"\bnot\s+(?:an?\s+)?(?:official|accepted|formal)\s+agreement\b", text_l):
                    continue
                return False, f"Unsupported causal or agreement phrasing detected: {sent.text}"

        # Verify location mentions (e.g. "Jonny Compound") appear in at least one cited incident's text
        if "jonny compound" in text_l or "at the compound" in text_l:
            cited_texts = " ".join(
                f"{full_records_by_id[iid].short_summary} {full_records_by_id[iid].detailed_context}"
                if iid in full_records_by_id
                else allowed_incidents_by_id[iid].short_summary
                for iid in sent.supporting_incident_ids
            ).lower()
            # Ensure a confrontation-only sentence does not assign Jonny Compound unless its cited record states it
            is_confrontation_only = all(
                allowed_incidents_by_id[iid].incident_type == "match_confrontation"
                for iid in sent.supporting_incident_ids
            )
            if is_confrontation_only and "jonny compound" not in full_records_by_id[sent.supporting_incident_ids[0]].short_summary.lower():
                return False, "Assigned unverified compound location to confrontation sentence."
            if "jonny compound" not in cited_texts:
                return False, "Sentence mentions Jonny Compound without support in cited records."

        # If a proposal incident is cited, ensure it is not described as accepted/official
        cites_proposal = any(
            allowed_incidents_by_id[iid].attribution_type == "attributed_proposal"
            for iid in sent.supporting_incident_ids
        )
        if cites_proposal and "informal" not in text_l and "proposal" not in text_l:
            return False, "Proposal sentence omits informal/proposal qualifier."

    return True, "ok"


class RivalryStoryIntelligenceService:
    """Evaluates incident relevance/evidence and composes a strictly traced 40-60 word story."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._explicit_settings = settings

    def _get_settings(self) -> Settings:
        return self._explicit_settings or get_settings()

    def evaluate_and_build(
        self,
        incidents: list[MatchedIncidentSummary],
        full_records_by_id: dict[str, IncidentRecord],
        teams: list[TeamRecord],
        requested_multi_side: bool,
        use_gemini: bool = False,
    ) -> tuple[
        Optional[StoryCardData],
        list[MatchedIncidentSummary],
        StoryIntelligenceDiagnostics,
    ]:
        classified: list[MatchedIncidentSummary] = []
        included: list[MatchedIncidentSummary] = []
        excluded_ids: list[str] = []
        category_map: dict[str, str] = {}
        notes: list[str] = []

        for item in incidents:
            full_rec = full_records_by_id.get(item.incident_id)
            clean_sources = sanitize_sources(item.sources)
            if full_rec is not None:
                rel_cat = classify_incident_relevance(full_rec, clean_sources)
            else:
                rel_cat = "ordinary_match" if item.incident_type in ORDINARY_MATCH_TYPES else "rivalry_incident"

            updated_item = item.model_copy(
                update={
                    "relevance_category": rel_cat,
                    "sources": clean_sources,
                }
            )
            classified.append(updated_item)
            category_map[item.incident_id] = rel_cat

            if rel_cat in {"ordinary_match", "general_commentary"}:
                excluded_ids.append(item.incident_id)
                continue

            if not clean_sources:
                excluded_ids.append(item.incident_id)
                notes.append(f"Excluded '{item.incident_id}' due to missing valid source records.")
                continue

            included.append(updated_item)

        has_both_sides = any(m.connects_both_sides for m in included)
        has_non_social_evidence = any(
            m.relevance_category in {"rivalry_incident", "attributed_statement"} for m in included
        )

        if not included or not has_non_social_evidence or (requested_multi_side and not has_both_sides):
            notes.append(
                "Insufficient documented rivalry evidence (ordinary match metadata, uncontextualized social posts, or general commentary cannot establish a rivalry)."
            )
            diagnostics = StoryIntelligenceDiagnostics(
                evidence_sufficient=False,
                story_generation_mode="none",
                included_incident_ids=[],
                excluded_incident_ids=[m.incident_id for m in classified],
                incident_categories=category_map,
                notes=notes,
            )
            return None, [], diagnostics

        narrative_order = {
            "territorial_dispute": 1,
            "dispute": 1,
            "controversy": 1,
            "livestream_statement": 2,
            "interview_statement": 2,
            "banter": 2,
            "informal_proposal": 3,
            "match_confrontation": 4,
            "social_media_post": 5,
        }
        ordered = sorted(
            included,
            key=lambda m: (
                0 if m.connects_both_sides else 1,
                0 if m.incident_date else 1,
                m.incident_date or "",
                narrative_order.get(m.incident_type, 3),
                -m.relevance_score,
            ),
        )

        deduped: list[MatchedIncidentSummary] = []
        seen_summaries: set[str] = set()
        for inc in ordered:
            norm_s = re.sub(r"\W+", " ", inc.short_summary.lower()).strip()
            if norm_s and norm_s not in seen_summaries:
                seen_summaries.add(norm_s)
                deduped.append(inc)

        allowed_by_id = {m.incident_id: m for m in deduped}
        story_card: Optional[StoryCardData] = None
        mode_used = "deterministic-fallback"

        if use_gemini:
            gemini_card = self._try_compose_with_gemini_sync(
                deduped, allowed_by_id, full_records_by_id, teams
            )
            if gemini_card is not None:
                story_card = gemini_card
                mode_used = "gemini"

        if story_card is None:
            story_card = self._compose_deterministic_story(deduped, full_records_by_id, teams)

        diagnostics = StoryIntelligenceDiagnostics(
            evidence_sufficient=True,
            story_generation_mode=mode_used,
            included_incident_ids=[m.incident_id for m in deduped],
            excluded_incident_ids=excluded_ids,
            incident_categories=category_map,
            notes=notes,
        )
        return story_card, deduped, diagnostics

    def _compose_deterministic_story(
        self,
        incidents: list[MatchedIncidentSummary],
        full_records_by_id: dict[str, IncidentRecord],
        teams: list[TeamRecord],
    ) -> StoryCardData:
        lead = incidents[0]
        title_candidate = next(
            (
                m
                for m in incidents
                if m.relevance_category == "rivalry_incident"
                and m.incident_type in {"territorial_dispute", "dispute", "controversy", "banter"}
            ),
            lead,
        )
        card_title = title_candidate.title

        # Prioritize dispute + proposal/statement + separate match confrontation (keeping unlinked social posts separate)
        prioritized = sorted(
            incidents,
            key=lambda m: (
                0
                if m.incident_type
                in {"territorial_dispute", "dispute", "controversy", "informal_proposal", "match_confrontation", "interview_statement", "banter"}
                else 1,
            ),
        )

        traced_sentences: list[StorySentenceTrace] = []
        seen_texts: set[str] = set()
        word_total = 0

        for inc in prioritized:
            sentence = inc.short_summary.strip()
            if not sentence:
                continue

            if inc.incident_type == "informal_proposal":
                base = sentence.rstrip(".")
                if "livestream" not in base.lower():
                    base = f"On livestream, {base[0].lower()}{base[1:]}"
                if "official" not in base.lower():
                    base = f"{base} (not an official agreement)"
                sentence = f"{base}."
            elif (
                inc.attribution_type == "attributed_claim"
                and "livestream" not in sentence.lower()
                and "interview" not in sentence.lower()
                and "attributed" not in sentence.lower()
                and "commented" not in sentence.lower()
            ):
                sentence = f"In an attributed statement, {sentence[0].lower()}{sentence[1:]}"
            elif inc.incident_type in {"match_confrontation", "social_media_post"} and traced_sentences:
                if not sentence.lower().startswith("separately"):
                    if sentence.lower().startswith("in a separate "):
                        sentence = "Separately, in a " + sentence[len("In a separate "):]
                    else:
                        sentence = f"Separately, {sentence[0].lower()}{sentence[1:]}"

            w = _count_words(sentence)
            if sentence not in seen_texts and word_total + w <= 60:
                traced_sentences.append(
                    StorySentenceTrace(
                        text=sentence,
                        supporting_incident_ids=[inc.incident_id],
                    )
                )
                seen_texts.add(sentence)
                word_total += w
            if word_total >= 45:
                break

        if word_total < 40:
            for inc in prioritized:
                full_rec = full_records_by_id.get(inc.incident_id)
                if not full_rec:
                    continue
                for detail_sentence in _split_sentences(full_rec.detailed_context):
                    if detail_sentence in seen_texts:
                        continue
                    w = _count_words(detail_sentence)
                    if word_total + w <= 60:
                        traced_sentences.append(
                            StorySentenceTrace(
                                text=detail_sentence,
                                supporting_incident_ids=[inc.incident_id],
                            )
                        )
                        seen_texts.add(detail_sentence)
                        word_total += w
                    if word_total >= 42:
                        break
                if word_total >= 42:
                    break

        short_story = " ".join(s.text for s in traced_sentences).strip()

        incident_date = next((m.incident_date for m in incidents if m.incident_date), None)
        involved_team_names = [t.name for t in teams] if teams else list(lead.involved_teams)

        unique_sources: list[SourceRecord] = []
        seen_src_ids: set[str] = set()
        for inc in incidents:
            for src in inc.sources:
                if src.source_id not in seen_src_ids:
                    seen_src_ids.add(src.source_id)
                    unique_sources.append(src)

        return StoryCardData(
            title=card_title,
            short_story=short_story,
            involved_teams=involved_team_names,
            incident_date=incident_date,
            attribution_label=_format_subtle_attribution(incidents),
            sources=unique_sources,
            show_card=True,
            sentence_traceability=traced_sentences,
        )

    def _try_compose_with_gemini_sync(
        self,
        incidents: list[MatchedIncidentSummary],
        allowed_by_id: dict[str, MatchedIncidentSummary],
        full_records_by_id: dict[str, IncidentRecord],
        teams: list[TeamRecord],
    ) -> Optional[StoryCardData]:
        settings = self._get_settings()
        if not settings.gemini_configured:
            return None

        payload = {
            "teams": [t.name for t in teams],
            "incidents": [
                {
                    "incident_id": m.incident_id,
                    "title": m.title,
                    "incident_type": m.incident_type,
                    "verification_status": m.verification_status,
                    "incident_date": m.incident_date,
                    "short_summary": m.short_summary,
                    "detailed_context": (
                        full_records_by_id[m.incident_id].detailed_context
                        if m.incident_id in full_records_by_id
                        else m.short_summary
                    ),
                }
                for m in incidents
            ],
        }

        try:
            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=12000),
            )
            candidate_models = _build_candidate_models(settings.gemini_model)

            response = None
            for idx, model_name in enumerate(candidate_models):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=json.dumps(payload, indent=2),
                        config=types.GenerateContentConfig(
                            system_instruction=STORY_SYSTEM_PROMPT,
                            temperature=0.0,
                            response_mime_type="application/json",
                        ),
                    )
                    break
                except genai_errors.APIError as api_err:
                    http_status = getattr(api_err, "code", None)
                    err_str = _sanitize_error(api_err)
                    is_retryable = http_status in RETRYABLE_HTTP_STATUSES or any(
                        str(code) in err_str for code in RETRYABLE_HTTP_STATUSES
                    )
                    logger.warning(
                        "Gemini story composition error on model=%s | http_status=%s | error=%s",
                        model_name,
                        http_status,
                        err_str,
                    )
                    if is_retryable and idx < len(candidate_models) - 1:
                        continue
                    return None

            if response is None:
                return None

            raw_text = re.sub(
                r"^```(?:json)?\s*|\s*```$", "", (response.text or "").strip(), flags=re.DOTALL
            )
            parsed = json.loads(raw_text)
            title = str(parsed.get("title", "")).strip()
            raw_sentences = parsed.get("sentences", [])
            if not isinstance(raw_sentences, list) or not raw_sentences:
                return None

            traced = [
                StorySentenceTrace(
                    text=" ".join(str(s.get("text", "")).split()).strip(),
                    supporting_incident_ids=[
                        str(iid).strip()
                        for iid in (s.get("supporting_incident_ids") or [])
                        if str(iid).strip()
                    ],
                )
                for s in raw_sentences
                if isinstance(s, dict) and str(s.get("text", "")).strip()
            ]

            valid_grounding, grounding_err = validate_sentence_grounding(
                traced, allowed_by_id, full_records_by_id
            )
            if not valid_grounding:
                logger.warning(
                    "Rejected Gemini story draft due to grounding audit (%s); using deterministic fallback.",
                    grounding_err,
                )
                return None

            short_story = " ".join(s.text for s in traced).strip()
            words = _count_words(short_story)
            if not title or words < 40 or words > 60:
                logger.info(
                    "Gemini story output outside expected word range (%d words); using deterministic fallback.",
                    words,
                )
                return None

            incident_date = next((m.incident_date for m in incidents if m.incident_date), None)
            involved_team_names = [t.name for t in teams] if teams else list(incidents[0].involved_teams)

            unique_sources: list[SourceRecord] = []
            seen_src_ids: set[str] = set()
            for inc in incidents:
                for src in inc.sources:
                    if src.source_id not in seen_src_ids:
                        seen_src_ids.add(src.source_id)
                        unique_sources.append(src)

            return StoryCardData(
                title=title,
                short_story=short_story,
                involved_teams=involved_team_names,
                incident_date=incident_date,
                attribution_label=_format_subtle_attribution(incidents),
                sources=unique_sources,
                show_card=True,
                sentence_traceability=traced,
            )
        except Exception as exc:
            logger.warning(
                "Gemini story composition failed (%s): %s; using deterministic fallback.",
                type(exc).__name__,
                _sanitize_error(exc),
            )
            return None
