from pathlib import Path
from typing import Optional

from .kb_storage import KnowledgeBaseStorage, LocalKnowledgeBaseStorage
from .universal_models import (
    EncounterBackstoryResponse,
    HydratedIncidentResponse,
    IncidentRecord,
    MatchEncounterRecord,
    MatchRecord,
    PersonRecord,
    SourceRecord,
    SportRecord,
    TeamRecord,
    TournamentRecord,
)


class UniversalKnowledgeBaseService:
    """Universal multi-sport & esports rivalry knowledge base loader and retriever.

    Validates all records via Pydantic models and retrieves incidents by
    sport_id, team_id(s), person_id, or match encounter without inventing data
    for unknown entities.
    """

    def __init__(
        self,
        kb_dir: Path,
        storage: Optional[KnowledgeBaseStorage] = None,
    ) -> None:
        self.kb_dir = kb_dir
        self.storage: KnowledgeBaseStorage = storage or LocalKnowledgeBaseStorage(kb_dir)
        self.version = 0
        self._load_and_validate()

    def reload(self) -> None:
        self._load_and_validate()
        self.version += 1

    def _load_json(self, filename: str) -> dict:
        return self.storage.read_doc(filename)

    def _load_optional_json(self, filename: str) -> dict:
        return self.storage.read_doc(filename, default={})

    def _load_and_validate(self) -> None:
        sports_raw = self._load_json("sports.json").get("sports", [])
        teams_raw = self._load_json("teams.json").get("teams", [])
        people_raw = self._load_json("people.json").get("people", [])
        sources_raw = self._load_json("sources.json").get("sources", [])
        incidents_raw = self._load_json("incidents.json").get("incidents", [])
        encounters_raw = self._load_json("encounters.json").get("encounters", [])
        tournaments_raw = self._load_optional_json("tournaments.json").get("tournaments", [])
        matches_raw = self._load_optional_json("matches.json").get("matches", [])

        self.sports: list[SportRecord] = [SportRecord(**item) for item in sports_raw]
        self.teams: list[TeamRecord] = [TeamRecord(**item) for item in teams_raw]
        self.people: list[PersonRecord] = [PersonRecord(**item) for item in people_raw]
        self.sources: list[SourceRecord] = [SourceRecord(**item) for item in sources_raw]
        self.incidents: list[IncidentRecord] = [IncidentRecord(**item) for item in incidents_raw]
        self.encounters: list[MatchEncounterRecord] = [
            MatchEncounterRecord(**item) for item in encounters_raw
        ]
        self.tournaments: list[TournamentRecord] = [
            TournamentRecord(**item) for item in tournaments_raw
        ]
        self.matches: list[MatchRecord] = [MatchRecord(**item) for item in matches_raw]

        self.sports_by_id = {s.sport_id: s for s in self.sports}
        self.teams_by_id = {t.team_id: t for t in self.teams}
        self.people_by_id = {p.person_id: p for p in self.people}
        self.sources_by_id = {src.source_id: src for src in self.sources}
        self.incidents_by_id = {inc.incident_id: inc for inc in self.incidents}
        self.tournaments_by_id = {t.tournament_id: t for t in self.tournaments}
        self.matches_by_id = {m.match_id: m for m in self.matches}
        self._matches_raw_by_id = {
            m.get("match_id"): m for m in matches_raw if isinstance(m, dict) and m.get("match_id")
        }

    def resolve_sport_id(self, sport_query: str) -> Optional[str]:
        q = sport_query.strip().lower()
        if not q:
            return None
        for sport in self.sports:
            if sport.sport_id.lower() == q or sport.name.lower() == q:
                return sport.sport_id
        return None

    def resolve_team_id(self, team_query: str) -> Optional[str]:
        q = team_query.strip().lower()
        if not q:
            return None
        for team in self.teams:
            candidates = [team.team_id, team.name]
            if team.short_name:
                candidates.append(team.short_name)
            candidates.extend(team.aliases)
            if any(c.lower() == q for c in candidates):
                return team.team_id
        return None

    def resolve_person_id(self, person_query: str) -> Optional[str]:
        q = person_query.strip().lower()
        if not q:
            return None
        for person in self.people:
            candidates = [person.person_id, person.name, *person.aliases]
            if any(c.lower() == q for c in candidates):
                return person.person_id
        return None

    def hydrate_incident(self, incident: IncidentRecord) -> HydratedIncidentResponse:
        sources = [
            self.sources_by_id[sid]
            for sid in incident.source_ids
            if sid in self.sources_by_id
        ]
        teams = [
            self.teams_by_id[tid]
            for tid in incident.involved_teams
            if tid in self.teams_by_id
        ]
        people = [
            self.people_by_id[pid]
            for pid in incident.involved_people
            if pid in self.people_by_id
        ]
        return HydratedIncidentResponse(
            incident=incident,
            sources=sources,
            teams=teams,
            people=people,
        )

    def get_incidents(
        self,
        sport_id: Optional[str] = None,
        team_id: Optional[str] = None,
        team_ids: Optional[list[str]] = None,
        person_id: Optional[str] = None,
        verification_status: Optional[str] = None,
    ) -> list[HydratedIncidentResponse]:
        """Retrieves hydrated incidents filtered by sport, team(s), person, or status.

        Returns an empty list whenever a requested entity ID/name is unknown so
        callers never receive fabricated or mismatched records.
        """
        resolved_sport: Optional[str] = None
        if sport_id is not None:
            resolved_sport = self.resolve_sport_id(sport_id)
            if resolved_sport is None:
                return []

        resolved_team: Optional[str] = None
        if team_id is not None:
            resolved_team = self.resolve_team_id(team_id)
            if resolved_team is None:
                return []

        resolved_team_list: list[str] = []
        if team_ids:
            for tq in team_ids:
                tid = self.resolve_team_id(tq)
                if tid is None:
                    return []
                resolved_team_list.append(tid)

        resolved_person: Optional[str] = None
        if person_id is not None:
            resolved_person = self.resolve_person_id(person_id)
            if resolved_person is None:
                return []

        results: list[HydratedIncidentResponse] = []
        for inc in self.incidents:
            if resolved_sport and inc.sport_id != resolved_sport:
                continue
            if resolved_team and resolved_team not in inc.involved_teams:
                continue
            if resolved_team_list and not all(
                tid in inc.involved_teams for tid in resolved_team_list
            ):
                continue
            if resolved_person and resolved_person not in inc.involved_people:
                continue
            if verification_status and inc.verification_status.lower() != verification_status.strip().lower():
                continue
            results.append(self.hydrate_incident(inc))

        return results

    def get_match_metadata(self, match_id: str) -> Optional[dict]:
        return self._matches_raw_by_id.get(match_id)

    def get_encounters_for_match(
        self,
        match_id: str,
        include_unapproved: bool = False,
    ) -> list[MatchEncounterRecord]:
        matched = [
            enc
            for enc in self.encounters
            if enc.match_id == match_id
            and (include_unapproved or enc.curation_status == "approved")
        ]
        # Sort safely: valid numeric timestamps first in ascending order, missing/invalid at the end
        return sorted(
            matched,
            key=lambda e: (
                0 if (e.timestamp_seconds is not None and e.timestamp_seconds >= 0) else 1,
                e.timestamp_seconds if (e.timestamp_seconds is not None and e.timestamp_seconds >= 0) else 0,
                e.encounter_id,
            ),
        )

    def get_encounter_backstory(
        self,
        match_id: Optional[str] = None,
        encounter_id: Optional[str] = None,
    ) -> list[EncounterBackstoryResponse]:
        results: list[EncounterBackstoryResponse] = []
        for enc in self.encounters:
            if encounter_id and enc.encounter_id != encounter_id:
                continue
            if match_id and enc.match_id != match_id:
                continue

            teams = [
                self.teams_by_id[tid]
                for tid in enc.involved_teams
                if tid in self.teams_by_id
            ]
            players = [
                self.people_by_id[pid]
                for pid in enc.involved_players
                if pid in self.people_by_id
            ]
            related_incidents = [
                self.hydrate_incident(self.incidents_by_id[iid])
                for iid in enc.related_incident_ids
                if iid in self.incidents_by_id
            ]
            results.append(
                EncounterBackstoryResponse(
                    encounter=enc,
                    teams=teams,
                    players=players,
                    related_incidents=related_incidents,
                )
            )
        return results
