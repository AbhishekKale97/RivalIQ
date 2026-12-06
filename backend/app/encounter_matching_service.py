from typing import Optional

from .story_intelligence_service import RivalryStoryIntelligenceService
from .universal_kb_service import UniversalKnowledgeBaseService
from .universal_models import (
    EncounterMatchRequest,
    EncounterMatchResponse,
    HydratedIncidentResponse,
    IncidentRecord,
    MatchEncounterRecord,
    MatchEncounterTimelineItem,
    MatchEncountersTimelineResponse,
    MatchedIncidentSummary,
    SourceRecord,
    TeamRecord,
)

META_INCIDENT_TYPES = {"tournament_context", "ordinary_match", "match_metadata"}
RIVALRY_INCIDENT_TYPES = {
    "territorial_dispute",
    "informal_proposal",
    "livestream_statement",
    "social_media_post",
    "match_confrontation",
    "banter",
    "interview_statement",
    "controversy",
    "dispute",
}


class EncounterMatchingService:
    """Matches live or stored match encounters against the Universal Knowledge Base
    and delegates relevance filtering + narrative composition to RivalryStoryIntelligenceService.
    """

    def __init__(
        self,
        kb: UniversalKnowledgeBaseService,
        story_intelligence: Optional[RivalryStoryIntelligenceService] = None,
    ) -> None:
        self.kb = kb
        self.story_intelligence = story_intelligence or RivalryStoryIntelligenceService()
        self._encounter_cache: dict[tuple[str, int, bool], EncounterMatchResponse] = {}

    def invalidate_cache(self) -> None:
        """Clears cached encounter story-card responses after KB/incident updates."""
        self._encounter_cache.clear()

    def _resolve_encounter_input(
        self, request: EncounterMatchRequest
    ) -> tuple[Optional[MatchEncounterRecord], Optional[str]]:
        if request.encounter_id:
            enc = next(
                (e for e in self.kb.encounters if e.encounter_id == request.encounter_id),
                None,
            )
            if enc is None:
                return None, f"Encounter '{request.encounter_id}' was not found in the knowledge base."
            return enc, None

        if request.match_id and not request.involved_teams and not request.involved_players:
            enc = next(
                (e for e in self.kb.encounters if e.match_id == request.match_id),
                None,
            )
            if enc is None:
                return None, f"No stored encounter found for match '{request.match_id}'."
            return enc, None

        if not request.sport_id:
            return None, "sport_id is required when matching inline encounter data."

        inline_enc = MatchEncounterRecord(
            encounter_id=request.encounter_id or f"inline-{request.match_id or 'encounter'}",
            sport_id=request.sport_id,
            match_id=request.match_id or "inline-match",
            involved_teams=request.involved_teams,
            involved_players=request.involved_players,
            timestamp=request.timestamp,
            related_incident_ids=[],
        )
        return inline_enc, None

    def match_encounter(
        self,
        request: EncounterMatchRequest,
        use_gemini_story: bool = False,
    ) -> EncounterMatchResponse:
        if request.encounter_id:
            cache_key = (request.encounter_id, getattr(self.kb, "version", 0), use_gemini_story)
            if cache_key in self._encounter_cache:
                return self._encounter_cache[cache_key]

        response = self._compute_match_encounter(request, use_gemini_story=use_gemini_story)
        if request.encounter_id:
            cache_key = (request.encounter_id, getattr(self.kb, "version", 0), use_gemini_story)
            self._encounter_cache[cache_key] = response
        return response

    def get_match_encounters_timeline(
        self,
        match_id: str,
        use_gemini_story: bool = True,
    ) -> MatchEncountersTimelineResponse:
        encounters = self.kb.get_encounters_for_match(match_id, include_unapproved=False)
        match_meta = self.kb.get_match_metadata(match_id) or {}
        video_meta = match_meta.get("video") or {} if isinstance(match_meta, dict) else {}

        items: list[MatchEncounterTimelineItem] = []
        sport_id: Optional[str] = match_meta.get("sport_id") if isinstance(match_meta, dict) else None
        tournament_name: Optional[str] = match_meta.get("tournament") if isinstance(match_meta, dict) else None

        for enc in encounters:
            if not sport_id:
                sport_id = enc.sport_id
            if not tournament_name and enc.tournament_name:
                tournament_name = enc.tournament_name

            matched = self.match_encounter(
                EncounterMatchRequest(encounter_id=enc.encounter_id),
                use_gemini_story=use_gemini_story,
            )

            # Hydrate teams & players even when show_card=False so timeline markers know participants
            teams_hydrated = matched.involved_teams or [
                self.kb.teams_by_id[tid]
                for tid in enc.involved_teams
                if tid in self.kb.teams_by_id
            ]
            players_hydrated = matched.involved_people or [
                self.kb.people_by_id[pid]
                for pid in enc.involved_players
                if pid in self.kb.people_by_id
            ]

            items.append(
                MatchEncounterTimelineItem(
                    encounter_id=enc.encounter_id,
                    sport_id=enc.sport_id,
                    tournament_id=enc.tournament_id,
                    tournament_name=enc.tournament_name or tournament_name,
                    match_id=enc.match_id,
                    match_label=enc.match_label,
                    timestamp_seconds=enc.timestamp_seconds,
                    end_timestamp_seconds=enc.end_timestamp_seconds,
                    timestamp_label=enc.timestamp_label,
                    timestamp=enc.timestamp,
                    is_curated_manual_timestamp=enc.is_curated_manual_timestamp,
                    timestamp_origin=enc.timestamp_origin,
                    curation_status=enc.curation_status,
                    no_story_reason=enc.no_story_reason,
                    involved_teams=teams_hydrated,
                    involved_players=players_hydrated,
                    related_incident_ids=enc.related_incident_ids,
                    source_ids=enc.source_ids,
                    show_card=matched.show_card,
                    has_relevant_backstory=matched.has_relevant_backstory,
                    story_card=matched.story_card,
                )
            )

        return MatchEncountersTimelineResponse(
            match_id=match_id,
            sport_id=sport_id,
            tournament_name=tournament_name,
            segment_start_seconds=video_meta.get("segment_start_seconds"),
            segment_end_seconds=video_meta.get("segment_end_seconds"),
            total_encounters=len(items),
            encounters=items,
        )

    def _compute_match_encounter(
        self,
        request: EncounterMatchRequest,
        use_gemini_story: bool = False,
    ) -> EncounterMatchResponse:
        encounter, lookup_err = self._resolve_encounter_input(request)
        if encounter is None:
            return EncounterMatchResponse(
                show_card=False,
                has_relevant_backstory=False,
                reason=lookup_err or "Encounter could not be resolved.",
                sport_id=request.sport_id,
                match_id=request.match_id,
                encounter_id=request.encounter_id,
            )

        resolved_sport = self.kb.resolve_sport_id(encounter.sport_id)
        if resolved_sport is None:
            return EncounterMatchResponse(
                show_card=False,
                has_relevant_backstory=False,
                reason=f"Sport '{encounter.sport_id}' is not registered in the knowledge base.",
                sport_id=encounter.sport_id,
                match_id=encounter.match_id,
                encounter_id=encounter.encounter_id,
            )

        # Resolve known teams and players in this encounter (without inventing unknown entities)
        resolved_team_ids: list[str] = []
        unresolved_team_count = 0
        for tq in encounter.involved_teams:
            tid = self.kb.resolve_team_id(tq)
            if tid is None:
                unresolved_team_count += 1
            elif tid not in resolved_team_ids:
                resolved_team_ids.append(tid)

        resolved_player_ids: list[str] = []
        for pq in encounter.involved_players:
            pid = self.kb.resolve_person_id(pq)
            if pid is not None and pid not in resolved_player_ids:
                resolved_player_ids.append(pid)

        # Map resolved players' documented teams only when fewer than two teams were explicitly given
        effective_team_ids = list(resolved_team_ids)
        if len(effective_team_ids) < 2:
            for pid in resolved_player_ids:
                person = self.kb.people_by_id.get(pid)
                if person:
                    for assoc_tid in person.associated_teams:
                        if assoc_tid not in effective_team_ids:
                            effective_team_ids.append(assoc_tid)

        requested_multi_side = (len(encounter.involved_teams) >= 2) or (
            len(effective_team_ids) >= 2
        )

        # Query UniversalKnowledgeBaseService for candidate incidents in this sport
        candidates_by_id: dict[str, HydratedIncidentResponse] = {}
        for tid in effective_team_ids:
            for item in self.kb.get_incidents(sport_id=resolved_sport, team_id=tid):
                candidates_by_id[item.incident.incident_id] = item
        for pid in resolved_player_ids:
            for item in self.kb.get_incidents(sport_id=resolved_sport, person_id=pid):
                candidates_by_id[item.incident.incident_id] = item

        if not candidates_by_id:
            return EncounterMatchResponse(
                show_card=False,
                has_relevant_backstory=False,
                reason="No documented historical incidents exist for these teams or players.",
                sport_id=resolved_sport,
                match_id=encounter.match_id,
                encounter_id=encounter.encounter_id,
            )

        effective_team_set = set(effective_team_ids)
        resolved_player_set = set(resolved_player_ids)

        matched_summaries: list[MatchedIncidentSummary] = []
        for item in candidates_by_id.values():
            inc: IncidentRecord = item.incident
            inc_team_set = set(inc.involved_teams)
            inc_player_set = set(inc.involved_people)

            team_overlap = effective_team_set.intersection(inc_team_set)
            player_overlap = resolved_player_set.intersection(inc_player_set)

            sides_represented = set(team_overlap)
            for pid in player_overlap:
                p_rec = self.kb.people_by_id.get(pid)
                if p_rec:
                    sides_represented.update(
                        t
                        for t in p_rec.associated_teams
                        if t in effective_team_set and (not inc_team_set or t in inc_team_set)
                    )

            connects_both_sides = len(sides_represented) >= 2

            # Avoid unrelated third-party rivalries when evaluating a specific 2-side matchup
            if requested_multi_side and len(inc_team_set) >= 2 and not connects_both_sides:
                continue
            if requested_multi_side and unresolved_team_count > 0 and not connects_both_sides:
                continue

            score = 0
            if connects_both_sides:
                score += 100
            score += len(player_overlap) * 25
            score += len(team_overlap) * 15
            if inc.incident_type in RIVALRY_INCIDENT_TYPES:
                score += 20
            if inc.verification_status == "Unverified information":
                score -= 50

            matched_summaries.append(
                MatchedIncidentSummary(
                    incident_id=inc.incident_id,
                    title=inc.title,
                    incident_type=inc.incident_type,
                    short_summary=inc.short_summary,
                    involved_teams=inc.involved_teams,
                    involved_people=inc.involved_people,
                    incident_date=inc.incident_date,
                    sources=item.sources,
                    attribution_type=inc.attribution_type,
                    verification_status=inc.verification_status,
                    connects_both_sides=connects_both_sides,
                    relevance_score=score,
                )
            )

        matched_summaries.sort(
            key=lambda m: (
                0 if m.incident_type not in META_INCIDENT_TYPES else 1,
                -m.relevance_score,
                m.incident_id,
            )
        )

        # Collect hydrated teams & people for story composition
        all_team_ids: list[str] = list(effective_team_ids)
        all_person_ids: list[str] = list(resolved_player_ids)
        for m in matched_summaries:
            for tid in m.involved_teams:
                if tid not in all_team_ids:
                    all_team_ids.append(tid)
            for pid in m.involved_people:
                if pid not in all_person_ids:
                    all_person_ids.append(pid)

        teams_out: list[TeamRecord] = [
            self.kb.teams_by_id[tid] for tid in all_team_ids if tid in self.kb.teams_by_id
        ]
        people_out = [
            self.kb.people_by_id[pid] for pid in all_person_ids if pid in self.kb.people_by_id
        ]

        story_card, included_for_story, diagnostics = self.story_intelligence.evaluate_and_build(
            incidents=matched_summaries,
            full_records_by_id=self.kb.incidents_by_id,
            teams=teams_out,
            requested_multi_side=requested_multi_side,
            use_gemini=use_gemini_story,
        )

        if story_card is None:
            return EncounterMatchResponse(
                show_card=False,
                has_relevant_backstory=False,
                reason="No sufficiently relevant rivalry or historical backstory connects this encounter.",
                sport_id=resolved_sport,
                match_id=encounter.match_id,
                encounter_id=encounter.encounter_id,
                intelligence_diagnostics=diagnostics,
            )

        # Update relevance categories on matched_summaries while keeping non-meta items prioritized
        cat_lookup = diagnostics.incident_categories
        annotated_summaries = [
            m.model_copy(
                update={"relevance_category": cat_lookup.get(m.incident_id, m.relevance_category)}
            )
            for m in matched_summaries
        ]

        from .story_intelligence_service import sanitize_sources

        sources_out: list[SourceRecord] = list(story_card.sources)
        seen_src_ids = {s.source_id for s in sources_out}
        # Include valid external match-broadcast sources from excluded ordinary_match records
        # so fans can open the match broadcast link without mixing ordinary metadata into the story.
        for m in annotated_summaries:
            if m.relevance_category == "ordinary_match":
                for src in sanitize_sources(m.sources):
                    if src.source_origin == "original_external" and src.source_id not in seen_src_ids:
                        seen_src_ids.add(src.source_id)
                        sources_out.append(src)

        story_card = story_card.model_copy(update={"sources": sources_out})

        attribution_labels: list[str] = []
        for m in included_for_story:
            if m.verification_status not in attribution_labels:
                attribution_labels.append(m.verification_status)

        return EncounterMatchResponse(
            show_card=True,
            has_relevant_backstory=True,
            reason="Relevant historical incidents found connecting the encounter participants.",
            sport_id=resolved_sport,
            match_id=encounter.match_id,
            encounter_id=encounter.encounter_id,
            relevant_incident_ids=[m.incident_id for m in annotated_summaries],
            matched_incidents=annotated_summaries,
            involved_teams=teams_out,
            involved_people=people_out,
            sources=sources_out,
            attribution_labels=attribution_labels,
            story_card=story_card,
            intelligence_diagnostics=diagnostics,
        )
