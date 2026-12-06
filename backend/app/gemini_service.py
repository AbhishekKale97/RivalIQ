import asyncio
import json
import logging
import re
from typing import Optional

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .config import Settings
from .knowledge_service import KnowledgeBaseService, _tokenize
from .models import AnswerSection, ChatResponse, SourceReference
from .universal_kb_service import UniversalKnowledgeBaseService
from .universal_models import HydratedIncidentResponse

logger = logging.getLogger("rivaliq.gemini")

FALLBACK_GEMINI_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
)
RETRYABLE_HTTP_STATUSES = {404, 429, 500, 502, 503, 504}


def _build_candidate_models(configured_model: str) -> list[str]:
    models = [configured_model]
    for fallback_model in FALLBACK_GEMINI_MODELS:
        if fallback_model not in models:
            models.append(fallback_model)
    return models


def _sanitize_error(exc: Exception) -> str:
    msg = str(exc) or type(exc).__name__
    msg = re.sub(r"(AIza|AQ\.)[0-9A-Za-z._-]+", "[REDACTED_KEY]", msg)
    msg = re.sub(r"(api[_-]?key=)[^\s&'\"]+", r"\1[REDACTED]", msg, flags=re.IGNORECASE)
    return msg[:240]


UNAVAILABLE_GUARD_PHRASES = (
    "exact timestamp",
    "what timestamp",
    "exact second",
    "minute did",
    "quote",
    "verbatim",
    "watch the video",
    "watched the video",
    "in the video at",
    "winner of the tournament",
    "who won match",
    "match 1",
    "match 2",
    "match 3",
    "match 4",
    "match 5",
    "day 2",
    "day 3",
    "points table",
    "kill count",
    "total kills",
)

SYSTEM_INSTRUCTIONS = """You are RivalIQ, an AI-powered universal sports and esports rivalry companion that helps fans understand the story behind rivalries and match moments.

Follow these strict grounding rules without exception:
1. Answer ONLY using the supplied knowledge base entries, team profiles, person profiles, and source context.
2. NEVER invent player quotes, dialogue, dates, conversations, timestamps, eliminations, placements, or match outcomes.
3. Explicitly distinguish verified facts (e.g., official ICC/IPL Code of Conduct sanctions or governing body releases), reported events (partially verified media reporting), attributed claims/proposals (e.g., Aaru's livestream proposal was NOT an official tournament agreement or rule), and unverified allegations (e.g., Aadi's poaching claims lack independent verification).
4. If the supplied knowledge base does not contain the answer (including requests for exact elimination timestamps, verbatim quotes, unrecorded matches, missing fixture dates, or missing stats), set "information_available": false and explain clearly that the information is not available.
5. Never pretend or imply that you have watched video frames.
6. Keep the tone concise, engaging, and easy for fans to follow (1-3 crisp sentences per section).

Return valid JSON matching this exact schema:
{
  "information_available": true,
  "unavailable_message": "",
  "backstory": "1-3 concise sentences explaining the rivalry origin, competitive history, or prior exchanges.",
  "what_happened": "1-3 concise sentences explaining the documented incident, banter, or sanction asked about.",
  "why_it_matters": "1-3 concise sentences explaining its competitive or disciplinary significance based strictly on the supplied context.",
  "the_bigger_picture": "1-3 concise sentences connecting this incident to the teams/players' broader rivalry context in the supplied entries.",
  "sources_and_confidence": "1-2 concise sentences listing the cited sources and explicitly distinguishing Verified facts from Reported events, Attributed claims, or Unverified allegations.",
  "used_story_ids": ["id_1", "id_2"],
  "classification": "short label e.g. Verified Fact or Reported Event"
}
"""


def _format_structured_sections(
    backstory: str,
    what_happened: str,
    why_it_matters: str,
    the_bigger_picture: str,
    sources_and_confidence: str,
) -> tuple[list[AnswerSection], str]:
    raw_sections = [
        ("backstory", "1. BACKSTORY", backstory.strip()),
        ("what_happened", "2. WHAT HAPPENED", what_happened.strip()),
        ("why_it_matters", "3. WHY IT MATTERS", why_it_matters.strip()),
        ("the_bigger_picture", "4. THE BIGGER PICTURE", the_bigger_picture.strip()),
        ("sources_and_confidence", "5. SOURCES & CONFIDENCE", sources_and_confidence.strip()),
    ]
    sections = [
        AnswerSection(key=key, heading=heading, content=content)
        for key, heading, content in raw_sections
        if content
    ]
    formatted_text = "\n\n".join(f"{sec.heading}\n{sec.content}" for sec in sections)
    return sections, formatted_text


ATTRIBUTION_TO_CLAIM_TYPE = {
    "verified_fact": "reported_fact",
    "reported_event": "reported_fact",
    "attributed_claim": "attributed_claim",
    "attributed_proposal": "attributed_proposal",
    "unverified_information": "clarification",
}


class CompanionAIService:
    """Generates strictly grounded answers using Gemini API or a clearly-labelled demo fallback."""

    def __init__(
        self,
        settings: Settings,
        kb: KnowledgeBaseService,
        universal_kb: Optional[UniversalKnowledgeBaseService] = None,
    ) -> None:
        self.settings = settings
        self.kb = kb
        self.universal_kb = universal_kb

    def _is_explicitly_out_of_scope(self, question: str) -> bool:
        q_lower = question.lower()
        return any(phrase in q_lower for phrase in UNAVAILABLE_GUARD_PHRASES)

    def _retrieve_universal_incidents(
        self,
        question: str,
        match_id: Optional[str] = None,
        team_id: Optional[str] = None,
        sport_id: Optional[str] = None,
        limit: int = 4,
    ) -> list[tuple[int, HydratedIncidentResponse]]:
        if self.universal_kb is None:
            return []

        q_lower = question.lower().strip()
        q_tokens = _tokenize(q_lower)
        candidates = self.universal_kb.get_incidents(
            sport_id=sport_id,
            team_id=team_id,
        )

        if match_id:
            match_rec = self.universal_kb.matches_by_id.get(match_id)
            if match_rec is not None:
                m_sport = match_rec.sport_id
                m_teams = set(match_rec.team_ids)
                candidates = [
                    item
                    for item in candidates
                    if (not m_sport or item.incident.sport_id == m_sport)
                    and (not m_teams or m_teams.issubset(set(item.incident.involved_teams)))
                ]
            else:
                return []

        scored: list[tuple[int, HydratedIncidentResponse]] = []
        for item in candidates:
            inc = item.incident
            score = 0

            for team in item.teams:
                aliases = [team.name, team.short_name or "", *team.aliases]
                if any(a and a.lower() in q_lower for a in aliases):
                    score += 5
                score += len(q_tokens.intersection(_tokenize(" ".join(aliases))))

            for person in item.people:
                aliases = [person.name, *person.aliases]
                if any(a and a.lower() in q_lower for a in aliases):
                    score += 6
                score += len(q_tokens.intersection(_tokenize(" ".join(aliases))))

            haystack = " ".join(
                [
                    inc.title,
                    inc.short_summary,
                    inc.detailed_context,
                    inc.incident_type.replace("_", " "),
                    inc.incident_date or "",
                ]
            )
            overlap = q_tokens.intersection(_tokenize(haystack))
            score += len(overlap)

            if score >= 3:
                scored.append((score, item))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:limit]

    @staticmethod
    def _incident_to_source_references(
        items: list[HydratedIncidentResponse],
    ) -> list[SourceReference]:
        refs: list[SourceReference] = []
        seen_ids: set[str] = set()
        for item in items:
            inc = item.incident
            claim_type = ATTRIBUTION_TO_CLAIM_TYPE.get(
                inc.attribution_type, "reported_fact"
            )
            for src in item.sources:
                if src.source_id in seen_ids:
                    continue
                seen_ids.add(src.source_id)
                refs.append(
                    SourceReference(
                        story_id=src.source_id,
                        title=src.title,
                        origin=src.publisher,
                        claim_type=claim_type,
                        status_label=inc.verification_status,
                        url=src.url,
                    )
                )
        return refs

    def _build_universal_demo_fallback(
        self,
        question: str,
        scored_items: list[tuple[int, HydratedIncidentResponse]],
        provider_label: str,
        disclaimer: str,
    ) -> ChatResponse:
        items = [item for _, item in scored_items]
        lead = items[0]
        lead_inc = lead.incident

        if lead_inc.attribution_type == "unverified_information":
            backstory = (
                f"[{lead_inc.verification_status}] {lead_inc.short_summary}"
            )
        else:
            backstory = lead_inc.short_summary

        what_happened = lead_inc.detailed_context
        if lead_inc.attribution_type in {"attributed_claim", "attributed_proposal", "unverified_information"}:
            what_happened = f"[{lead_inc.verification_status}] {what_happened}"

        teams_text = " vs ".join(t.name for t in lead.teams) or "the involved sides"
        why_it_matters = (
            f"This documented entry records competitive tension involving {teams_text}"
            + (f" ({lead_inc.incident_date})." if lead_inc.incident_date else ".")
        )
        bigger_picture = (
            "RivalIQ grounds every answer strictly in curated incident records without inventing missing dates, quotes, or broadcast timestamps."
        )

        statuses = []
        for it in items:
            st = it.incident.verification_status
            if st not in statuses:
                statuses.append(st)
        src_titles = [
            f"{s.title} ({s.publisher})"
            for it in items
            for s in it.sources
        ][:4]
        sources_and_confidence = (
            f"Verification classification: {', '.join(statuses)}. "
            + (f"Sources: {'; '.join(src_titles)}." if src_titles else "")
        ).strip()

        sections, formatted_answer = _format_structured_sections(
            backstory=backstory,
            what_happened=what_happened,
            why_it_matters=why_it_matters,
            the_bigger_picture=bigger_picture,
            sources_and_confidence=sources_and_confidence,
        )

        return ChatResponse(
            answer=formatted_answer,
            sections=sections,
            mode="demo-fallback",
            provider_label=provider_label,
            classification=" + ".join(statuses) or "Universal KB Context",
            grounded=True,
            sources=self._incident_to_source_references(items),
            disclaimer=disclaimer,
        )

    def _build_universal_gemini_prompt(
        self,
        question: str,
        items: list[HydratedIncidentResponse],
        sport_id: Optional[str] = None,
    ) -> str:
        context_payload = {
            "sport_filter": sport_id,
            "incidents": [
                {
                    "incident_id": item.incident.incident_id,
                    "sport_id": item.incident.sport_id,
                    "title": item.incident.title,
                    "incident_type": item.incident.incident_type,
                    "incident_date": item.incident.incident_date,
                    "attribution_type": item.incident.attribution_type,
                    "verification_status": item.incident.verification_status,
                    "teams": [t.name for t in item.teams],
                    "people": [p.name for p in item.people],
                    "short_summary": item.incident.short_summary,
                    "detailed_context": item.incident.detailed_context,
                    "sources": [
                        {
                            "source_id": s.source_id,
                            "title": s.title,
                            "publisher": s.publisher,
                            "url": s.url,
                            "source_origin": s.source_origin,
                        }
                        for s in item.sources
                    ],
                }
                for item in items
            ],
        }
        return (
            f"SUPPLIED UNIVERSAL KNOWLEDGE BASE:\n{json.dumps(context_payload, indent=2)}\n\n"
            f"USER QUESTION:\n{question}"
        )

    def _select_retrieval_source(
        self,
        question: str,
        match_id: Optional[str],
        team_id: Optional[str],
        sport_id: Optional[str],
        allow_universal_fallback: bool,
    ) -> tuple[list[tuple[int, dict]], list[tuple[int, HydratedIncidentResponse]]]:
        legacy_allowed = (
            not sport_id or sport_id.strip().lower() == "bgmi"
        ) and (
            not match_id or match_id == "bgms-s5-gf-d1-m6"
        )

        legacy_hits: list[tuple[int, dict]] = []
        if legacy_allowed:
            legacy_hits = self.kb.retrieve_relevant_stories(
                question=question,
                match_id=match_id,
                team_id=team_id,
                limit=4,
            )

        if legacy_hits and legacy_hits[0][0] >= 2 and match_id == "bgms-s5-gf-d1-m6":
            # Keep SouL vs OG BGMS stories primary unless question specifically matches non-BGMS entities unscoped
            if not allow_universal_fallback:
                return legacy_hits, []

        uni_match_id = None if allow_universal_fallback else match_id
        universal_hits = self._retrieve_universal_incidents(
            question=question,
            match_id=uni_match_id,
            team_id=team_id,
            sport_id=sport_id,
            limit=4,
        )

        if universal_hits and (
            not legacy_hits
            or legacy_hits[0][0] < 2
            or (
                allow_universal_fallback
                and universal_hits[0][0] > legacy_hits[0][0]
                and universal_hits[0][1].incident.sport_id != "bgmi"
            )
        ):
            return [], universal_hits

        if legacy_hits and legacy_hits[0][0] >= 2:
            return legacy_hits, []

        return [], universal_hits

    def _build_demo_fallback(
        self,
        question: str,
        match_id: Optional[str],
        team_id: Optional[str],
        reason_override: Optional[str] = None,
        sport_id: Optional[str] = None,
        allow_universal_fallback: bool = False,
    ) -> ChatResponse:
        provider_label = reason_override or "Demo Fallback (Gemini API Key Not Configured)"
        disclaimer = (
            "Answered via RivalIQ Demo Fallback from curated local JSON knowledge base "
            "after a Gemini API request error."
            if reason_override
            else "Answered via RivalIQ Demo Fallback from curated local JSON knowledge base "
            "(Gemini API key not configured)."
        )

        if self._is_explicitly_out_of_scope(question):
            return ChatResponse(
                answer=(
                    "That specific information is not available in the current RivalIQ knowledge base. "
                    "RivalIQ does not watch raw video frames and does not invent individual elimination "
                    "timestamps, verbatim player quotes, or unverified match statistics."
                ),
                sections=[],
                mode="demo-fallback",
                provider_label=provider_label,
                classification="Information Not Available • Grounded Boundary",
                grounded=True,
                sources=[],
                disclaimer=disclaimer,
            )

        matches, universal_hits = self._select_retrieval_source(
            question=question,
            match_id=match_id,
            team_id=team_id,
            sport_id=sport_id,
            allow_universal_fallback=allow_universal_fallback,
        )

        if universal_hits:
            return self._build_universal_demo_fallback(
                question=question,
                scored_items=universal_hits,
                provider_label=provider_label,
                disclaimer=disclaimer,
            )

        if not matches or matches[0][0] < 2:
            return ChatResponse(
                answer=(
                    "This information is not available in the current RivalIQ knowledge base. "
                    "RivalIQ covers documented rivalries across BGMI and Cricket, "
                    "and does not invent missing quotes, dates, stats, or timestamps."
                ),
                sections=[],
                mode="demo-fallback",
                provider_label=provider_label,
                classification="Information Not Available • Grounded Boundary",
                grounded=True,
                sources=[],
                disclaimer=disclaimer,
            )

        selected_stories = [story for score, story in matches if score >= 2]
        story_map = {s["story_id"]: s for s in self.kb.get_match_stories_context(match_id, team_id)}
        lead = selected_stories[0]

        dispute = story_map.get("jonny-compound-dispute")
        livestream = story_map.get("aaru-livestream-perspective")
        proposal = story_map.get("aaru-informal-proposal")
        gunday = story_map.get("soul-gunday-post")
        confrontation = story_map.get("atanki-goblin-confrontation")

        backstory_parts = []
        if dispute:
            backstory_parts.append(dispute["summary"])
        if livestream:
            backstory_parts.append(f"[Attributed Claim] {livestream['summary']}")
        if gunday and lead["story_id"] != "soul-gunday-post":
            backstory_parts.append(gunday["summary"])
        backstory = " ".join(backstory_parts) or lead["summary"]

        what_happened = f"{lead['summary']} {lead['details']}"
        if lead["claim_type"] in {"attributed_claim", "attributed_proposal"}:
            what_happened = f"[{lead['status_label']}] {what_happened}"

        why_it_matters = (
            "Because Jonny Compound sits directly between Orangutan's Rozhok landing area and Team SouL's "
            "School/Apartments sector on Erangel, control of that boundary shapes early-game looting safety, "
            "rotation lanes, and mid-map positioning."
        )
        if confrontation and lead["story_id"] == "atanki-goblin-confrontation":
            why_it_matters += (
                " An early elimination at a contested drop border puts immediate pressure on squad positioning "
                "and rotational control."
            )

        bigger_picture = (
            "In BGMS Season 5 Grand Finals (Day 1, Match 6), pre-match tension—including Aaru's informal "
            "territorial proposal (not an official tournament rule) and SouL's \"Gunday\" post—turned an "
            "Erangel compound clash into a focal point of the SouL vs Orangutan rivalry."
        )
        if confrontation and lead["story_id"] != "atanki-goblin-confrontation":
            bigger_picture += f" That tension carried onto the server when {confrontation['summary']}"

        reported_titles = [
            s["title"] for s in selected_stories if s["claim_type"] == "reported_fact"
        ]
        attributed_titles = [
            s["title"]
            for s in selected_stories
            if s["claim_type"] in {"attributed_claim", "attributed_proposal"}
        ]
        confidence_parts = []
        if reported_titles:
            confidence_parts.append(f"Reported context: {', '.join(reported_titles)}.")
        if attributed_titles:
            confidence_parts.append(
                f"Attributed claims/proposals (not official rules): {', '.join(attributed_titles)}."
            )
        sources_and_confidence = " ".join(confidence_parts) or "Grounded in RivalIQ curated local JSON."

        sections, formatted_answer = _format_structured_sections(
            backstory=backstory,
            what_happened=what_happened,
            why_it_matters=why_it_matters,
            the_bigger_picture=bigger_picture,
            sources_and_confidence=sources_and_confidence,
        )

        sources = [self.kb.to_source_reference(s) for s in selected_stories]
        classifications = []
        for s in selected_stories:
            if s["status_label"] not in classifications:
                classifications.append(s["status_label"])

        return ChatResponse(
            answer=formatted_answer,
            sections=sections,
            mode="demo-fallback",
            provider_label=provider_label,
            classification=" + ".join(classifications[:2]) or lead["status_label"],
            grounded=True,
            sources=sources,
            disclaimer=disclaimer,
        )

    def _build_gemini_prompt(
        self,
        question: str,
        match_context: Optional[dict],
        priority_story_ids: list[str],
        all_match_stories: list[dict],
    ) -> str:
        context_payload = {
            "match_context": match_context,
            "priority_story_ids_for_question": priority_story_ids,
            "teams": [
                {
                    "team_id": t.get("team_id"),
                    "name": t.get("name"),
                    "sport_id": t.get("sport_id"),
                    "drop_zone": t.get("erangel_drop_zone"),
                    "contested_zones": t.get("contested_zones", []),
                    "players_in_kb": t.get("players_in_kb", []),
                }
                for t in self.kb.teams
                if not (match_context and match_context.get("team_ids"))
                or t.get("team_id") in match_context.get("team_ids", [])
            ],
            "knowledge_entries": [
                {
                    "story_id": s["story_id"],
                    "title": s["title"],
                    "category": s["category"],
                    "claim_type": s["claim_type"],
                    "status_label": s["status_label"],
                    "teams": s["teams"],
                    "summary": s["summary"],
                    "details": s["details"],
                    "source": s["source"],
                }
                for s in all_match_stories
            ],
        }
        return (
            f"SUPPLIED KNOWLEDGE BASE:\n{json.dumps(context_payload, indent=2)}\n\n"
            f"USER QUESTION:\n{question}"
        )

    async def answer_question(
        self,
        question: str,
        match_id: Optional[str] = None,
        team_id: Optional[str] = None,
        sport_id: Optional[str] = None,
        allow_universal_fallback: bool = False,
    ) -> ChatResponse:
        clean_question = question.strip()

        if not self.settings.gemini_configured:
            logger.info(
                "GEMINI_API_KEY not configured (env_file_exists=%s); serving Demo Fallback.",
                self.settings.env_file_exists,
            )
            return self._build_demo_fallback(
                clean_question,
                match_id,
                team_id,
                sport_id=sport_id,
                allow_universal_fallback=allow_universal_fallback,
            )

        if self._is_explicitly_out_of_scope(clean_question):
            return ChatResponse(
                answer=(
                    "That specific information is not available in the current RivalIQ knowledge base. "
                    "RivalIQ answers strictly from curated match text sources—it has not watched the video "
                    "and does not invent player quotes, individual elimination timestamps, or missing match stats."
                ),
                sections=[],
                mode="gemini",
                provider_label=f"Gemini ({self.settings.gemini_model})",
                classification="Information Not Available • Grounded Boundary",
                grounded=True,
                sources=[],
                disclaimer="Strictly grounded to the RivalIQ knowledge base.",
            )

        match_context = self.kb.get_match_context(match_id) if match_id else None
        retrieved, universal_hits = self._select_retrieval_source(
            question=clean_question,
            match_id=match_id,
            team_id=team_id,
            sport_id=sport_id,
            allow_universal_fallback=allow_universal_fallback,
        )
        use_universal_mode = bool(universal_hits)

        if not use_universal_mode and (not retrieved or retrieved[0][0] < 2):
            return ChatResponse(
                answer=(
                    "This information is not available in the current RivalIQ knowledge base. "
                    "RivalIQ covers documented rivalries across BGMI and Cricket, "
                    "and does not invent missing quotes, dates, stats, or timestamps."
                ),
                sections=[],
                mode="gemini",
                provider_label=f"Gemini ({self.settings.gemini_model})",
                classification="Information Not Available • Grounded Boundary",
                grounded=True,
                sources=[],
                disclaimer="Strictly grounded to the RivalIQ knowledge base.",
            )

        if use_universal_mode:
            matched_items = [item for _, item in universal_hits]
            item_lookup = {it.incident.incident_id: it for it in matched_items}
            prompt = self._build_universal_gemini_prompt(
                clean_question, matched_items, sport_id=sport_id
            )
            story_lookup = {}
            priority_ids = []
            all_match_stories = []
        else:
            item_lookup = {}
            priority_ids = [s["story_id"] for _, s in retrieved]
            all_match_stories = self.kb.get_match_stories_context(match_id, team_id)
            story_lookup = {s["story_id"]: s for s in self.kb.stories}
            prompt = self._build_gemini_prompt(
                clean_question, match_context, priority_ids, all_match_stories
            )

        try:
            client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=15000),
            )

            response = None
            active_model = self.settings.gemini_model
            candidate_models = _build_candidate_models(self.settings.gemini_model)

            for idx, model_name in enumerate(candidate_models):
                try:
                    logger.info("Executing Gemini API call (model=%s)", model_name)
                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_INSTRUCTIONS,
                            temperature=0.1,
                            response_mime_type="application/json",
                        ),
                    )
                    active_model = model_name
                    break
                except genai_errors.APIError as api_err:
                    http_status = getattr(api_err, "code", None)
                    err_str = _sanitize_error(api_err)
                    is_retryable = http_status in RETRYABLE_HTTP_STATUSES or any(
                        str(code) in err_str for code in RETRYABLE_HTTP_STATUSES
                    )
                    logger.warning(
                        "Gemini API error on model=%s | http_status=%s | error=%s",
                        model_name,
                        http_status,
                        err_str,
                    )
                    if is_retryable and idx < len(candidate_models) - 1:
                        logger.info(
                            "Retrying Gemini request with fallback model=%s",
                            candidate_models[idx + 1],
                        )
                        await asyncio.sleep(0.35)
                        continue
                    raise

            if response is None:
                raise ValueError("No response returned from Gemini")

            raw_text = (response.text or "").strip()
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)
            parsed = json.loads(raw_text)

            info_available = bool(parsed.get("information_available", True))
            used_ids = parsed.get("used_story_ids", []) or []
            classification = str(
                parsed.get("classification", "Gemini Grounded Companion Answer")
            ).strip()

            if not info_available:
                unavailable_msg = str(
                    parsed.get(
                        "unavailable_message",
                        "This information is not available in the current RivalIQ knowledge base.",
                    )
                ).strip()
                return ChatResponse(
                    answer=unavailable_msg,
                    sections=[],
                    mode="gemini",
                    provider_label=f"Gemini ({active_model})",
                    classification="Information Not Available • Grounded Boundary",
                    grounded=True,
                    sources=[],
                    disclaimer="Strictly grounded to the RivalIQ knowledge base.",
                )

            sections, formatted_answer = _format_structured_sections(
                backstory=str(parsed.get("backstory", "")),
                what_happened=str(parsed.get("what_happened", "")),
                why_it_matters=str(parsed.get("why_it_matters", "")),
                the_bigger_picture=str(parsed.get("the_bigger_picture", "")),
                sources_and_confidence=str(parsed.get("sources_and_confidence", "")),
            )

            if not formatted_answer:
                raise ValueError("Empty structured answer returned from Gemini")

            sources: list[SourceReference] = []
            if use_universal_mode:
                used_items = [item_lookup[iid] for iid in used_ids if iid in item_lookup]
                if not used_items:
                    used_items = [item for _, item in universal_hits]
                sources = self._incident_to_source_references(used_items)
            else:
                for sid in used_ids:
                    if sid in story_lookup:
                        sources.append(self.kb.to_source_reference(story_lookup[sid]))
                if not sources:
                    sources = [self.kb.to_source_reference(s) for _, s in retrieved[:3]]

            return ChatResponse(
                answer=formatted_answer,
                sections=sections,
                mode="gemini",
                provider_label=f"Gemini ({active_model})",
                classification=classification,
                grounded=True,
                sources=sources,
                disclaimer="Generated by Gemini strictly grounded to RivalIQ's curated knowledge base.",
            )
        except Exception as exc:
            http_status = getattr(exc, "code", None)
            safe_err = _sanitize_error(exc)
            logger.warning(
                "Gemini API call failed (%s | http_status=%s): %s; falling back to demo KB.",
                type(exc).__name__,
                http_status,
                safe_err,
            )
            return self._build_demo_fallback(
                clean_question,
                match_id,
                team_id,
                reason_override="Demo Fallback (Gemini API Error — Using Curated KB)",
                sport_id=sport_id,
                allow_universal_fallback=allow_universal_fallback,
            )
