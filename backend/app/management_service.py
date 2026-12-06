import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .encounter_matching_service import EncounterMatchingService
from .universal_kb_service import UniversalKnowledgeBaseService
from .universal_models import (
    BroadcastVideoMetadata,
    CurationStatus,
    EncounterCreateRequest,
    EncounterMatchRequest,
    EncounterValidationResult,
    ManagedEncounterResponse,
    ManagementCatalogResponse,
    MatchCreateRequest,
    MatchCreateResponse,
    MatchEncounterRecord,
    MatchRecord,
    TournamentCreateRequest,
    TournamentDetailResponse,
    TournamentRecord,
    TournamentSummary,
)


class ConflictError(ValueError):
    """Raised when creating a duplicate or conflicting tournament, match, or encounter."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or f"item-{uuid.uuid4().hex[:6]}"


def parse_timestamp_label(label: str) -> int:
    """Parses strict MM:SS or HH:MM:SS timestamp strings into total seconds."""
    cleaned = label.strip()
    if not cleaned:
        raise ValueError("Timestamp label cannot be empty.")
    parts = cleaned.split(":")
    if len(parts) not in {2, 3}:
        raise ValueError(
            f"Invalid timestamp format '{label}'. Use MM:SS or HH:MM:SS."
        )
    if not all(part.isdigit() for part in parts):
        raise ValueError(
            f"Invalid timestamp format '{label}'. All segments must be non-negative integers."
        )

    nums = [int(p) for p in parts]
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValueError(
                f"Invalid timestamp '{label}': seconds must be between 00 and 59."
            )
        return minutes * 60 + seconds

    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValueError(
            f"Invalid timestamp '{label}': minutes and seconds must be between 00 and 59."
        )
    return hours * 3600 + minutes * 60 + seconds


def format_timestamp_seconds(seconds: int) -> str:
    """Formats non-negative integer seconds as H:MM:SS or M:SS."""
    if seconds < 0:
        raise ValueError("Timestamp seconds cannot be negative.")
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class TournamentEncounterManagementService:
    """Generic multi-sport curation & management service for tournaments, matches, and encounters.

    Validates participants, timestamps, match membership, incident/source references,
    and duplicates before encounters can be approved onto the Phase 5 public timeline.
    """

    def __init__(
        self,
        universal_kb: UniversalKnowledgeBaseService,
        matcher: EncounterMatchingService,
        on_kb_updated: Optional[Callable[[], None]] = None,
    ) -> None:
        self.kb = universal_kb
        self.matcher = matcher
        self._on_kb_updated = on_kb_updated

    def _read_json_list(self, filename: str, key: str) -> tuple[dict, list[dict]]:
        path = self.kb.kb_dir / filename
        if not path.exists():
            data: dict = {"schema_version": "1.0", key: []}
            return data, []
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        items = data.setdefault(key, [])
        return data, items

    def _write_json_file(self, filename: str, payload: dict) -> None:
        path = self.kb.kb_dir / filename
        tmp_path = self.kb.kb_dir / f".{filename}.tmp"
        with tmp_path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        tmp_path.replace(path)

    def _refresh_runtime_state(self) -> None:
        self.kb.reload()
        self.matcher.invalidate_cache()
        if self._on_kb_updated is not None:
            self._on_kb_updated()

    def get_catalog(self) -> ManagementCatalogResponse:
        return ManagementCatalogResponse(
            sports=self.kb.sports,
            teams=self.kb.teams,
            people=self.kb.people,
            incidents=self.kb.incidents,
            sources=self.kb.sources,
            tournaments=self.list_tournaments(),
            matches=self.kb.matches,
            encounters=self.kb.encounters,
        )

    def list_tournaments(
        self, sport_id: Optional[str] = None
    ) -> list[TournamentSummary]:
        resolved_sport: Optional[str] = None
        if sport_id:
            resolved_sport = self.kb.resolve_sport_id(sport_id)
            if resolved_sport is None:
                return []

        summaries: list[TournamentSummary] = []
        for tournament in self.kb.tournaments:
            if resolved_sport and tournament.sport_id != resolved_sport:
                continue
            match_count = sum(
                1 for m in self.kb.matches if m.tournament_id == tournament.tournament_id
            )
            summaries.append(
                TournamentSummary(tournament=tournament, match_count=match_count)
            )
        return summaries

    def create_tournament(self, payload: TournamentCreateRequest) -> TournamentRecord:
        resolved_sport = self.kb.resolve_sport_id(payload.sport_id)
        if resolved_sport is None:
            raise ValueError(
                f"Sport '{payload.sport_id}' is not registered in the knowledge base."
            )

        clean_name = payload.name.strip()
        if not clean_name:
            raise ValueError("Tournament name cannot be empty.")

        clean_season = payload.season.strip() if payload.season else None
        raw_id = (
            _slugify(payload.tournament_id)
            if payload.tournament_id
            else _slugify(
                f"{resolved_sport}-{clean_name}-{clean_season}"
                if clean_season
                else f"{resolved_sport}-{clean_name}"
            )
        )

        if raw_id in self.kb.tournaments_by_id:
            raise ConflictError(f"Tournament '{raw_id}' already exists.")

        for existing in self.kb.tournaments:
            same_sport = (existing.sport_id or "").lower() == resolved_sport.lower()
            same_name = existing.name.strip().lower() == clean_name.lower()
            same_season = (existing.season or "").strip().lower() == (
                clean_season or ""
            ).lower()
            if same_sport and same_name and same_season:
                raise ConflictError(
                    f"Tournament '{clean_name}' ({clean_season or 'unspecified season'}) already exists as '{existing.tournament_id}'."
                )

        record = TournamentRecord(
            tournament_id=raw_id,
            name=clean_name,
            sport_id=resolved_sport,
            season=clean_season,
            stage=payload.stage.strip() if payload.stage else clean_name,
            max_teams=payload.max_teams,
            notes=payload.notes.strip() if payload.notes else None,
            created_at=_utc_now_iso(),
        )

        data, items = self._read_json_list("tournaments.json", "tournaments")
        items.append(record.model_dump())
        self._write_json_file("tournaments.json", data)
        self._refresh_runtime_state()
        return record

    def get_tournament_detail(self, tournament_id: str) -> TournamentDetailResponse:
        tournament = self.kb.tournaments_by_id.get(tournament_id)
        if tournament is None:
            raise KeyError(f"Tournament '{tournament_id}' not found.")
        matches = [m for m in self.kb.matches if m.tournament_id == tournament_id]
        return TournamentDetailResponse(tournament=tournament, matches=matches)

    def create_match(self, payload: MatchCreateRequest) -> MatchCreateResponse:
        if not payload.tournament_id:
            raise ValueError("tournament_id is required to create a match.")
        tournament = self.kb.tournaments_by_id.get(payload.tournament_id)
        if tournament is None:
            raise KeyError(f"Tournament '{payload.tournament_id}' not found.")

        sport_id = self.kb.resolve_sport_id(tournament.sport_id or "")
        if sport_id is None:
            raise ValueError(
                f"Tournament '{tournament.tournament_id}' is missing a valid sport_id."
            )

        clean_label = payload.match_label.strip()
        if not clean_label:
            raise ValueError("Match label cannot be empty.")

        resolved_teams: list[str] = []
        for tq in payload.team_ids:
            tid = self.kb.resolve_team_id(tq)
            if tid is None:
                raise ValueError(f"Team '{tq}' was not found in the knowledge base.")
            team_rec = self.kb.teams_by_id[tid]
            if team_rec.sport_id != sport_id:
                raise ValueError(
                    f"Team '{team_rec.name}' belongs to sport '{team_rec.sport_id}', not '{sport_id}'."
                )
            if tid not in resolved_teams:
                resolved_teams.append(tid)

        resolved_players: list[str] = []
        for pq in payload.player_ids:
            pid = self.kb.resolve_person_id(pq)
            if pid is None:
                raise ValueError(f"Player '{pq}' was not found in the knowledge base.")
            person_rec = self.kb.people_by_id[pid]
            if person_rec.sport_id and person_rec.sport_id != sport_id:
                raise ValueError(
                    f"Player '{person_rec.name}' belongs to sport '{person_rec.sport_id}', not '{sport_id}'."
                )
            if pid not in resolved_players:
                resolved_players.append(pid)

        if (
            payload.segment_start_seconds is not None
            and payload.segment_end_seconds is not None
            and payload.segment_end_seconds < payload.segment_start_seconds
        ):
            raise ValueError("segment_end_seconds cannot be earlier than segment_start_seconds.")

        if (
            payload.duration_seconds is not None
            and payload.segment_end_seconds is not None
            and payload.segment_end_seconds > payload.duration_seconds
        ):
            raise ValueError("segment_end_seconds cannot exceed match duration_seconds.")

        match_id = (
            _slugify(payload.match_id)
            if payload.match_id
            else _slugify(f"{tournament.tournament_id}-{clean_label}")
        )
        if match_id in self.kb.matches_by_id:
            raise ConflictError(f"Match '{match_id}' already exists.")

        has_video_fields = any(
            v is not None
            for v in (
                payload.video_provider,
                payload.video_id,
                payload.broadcast_url,
                payload.duration_seconds,
                payload.segment_start_seconds,
                payload.segment_end_seconds,
            )
        )
        video_meta = None
        if has_video_fields:
            seg_start = payload.segment_start_seconds
            seg_end = payload.segment_end_seconds
            video_meta = BroadcastVideoMetadata(
                provider=payload.video_provider,
                video_id=payload.video_id,
                broadcast_url=payload.broadcast_url,
                duration_seconds=payload.duration_seconds,
                segment_start_seconds=seg_start,
                segment_end_seconds=seg_end,
                segment_start_label=(
                    format_timestamp_seconds(seg_start) if seg_start is not None else None
                ),
                segment_end_label=(
                    format_timestamp_seconds(seg_end) if seg_end is not None else None
                ),
            )

        record = MatchRecord(
            match_id=match_id,
            tournament_id=tournament.tournament_id,
            sport_id=sport_id,
            match_label=clean_label,
            tournament=tournament.stage or tournament.name,
            stage=payload.stage.strip() if payload.stage else tournament.stage,
            map=payload.map.strip() if payload.map else None,
            team_ids=resolved_teams,
            player_ids=resolved_players,
            duration_seconds=payload.duration_seconds,
            broadcast_info=payload.broadcast_info.strip() if payload.broadcast_info else None,
            video=video_meta,
            created_at=_utc_now_iso(),
        )

        data, items = self._read_json_list("matches.json", "matches")
        items.append(record.model_dump())
        self._write_json_file("matches.json", data)
        self._refresh_runtime_state()
        return MatchCreateResponse(
            match=record,
            message=f"Match '{clean_label}' created under tournament '{tournament.name}'.",
        )

    def list_managed_encounters(
        self,
        match_id: Optional[str] = None,
        curation_status: Optional[CurationStatus] = None,
    ) -> list[ManagedEncounterResponse]:
        results: list[ManagedEncounterResponse] = []
        for enc in self.kb.encounters:
            if match_id and enc.match_id != match_id:
                continue
            if curation_status and enc.curation_status != curation_status:
                continue
            validation = self._validate_encounter_fields(
                match_id=enc.match_id,
                sport_id=enc.sport_id,
                involved_teams=enc.involved_teams,
                involved_players=enc.involved_players,
                timestamp_seconds=enc.timestamp_seconds,
                end_timestamp_seconds=enc.end_timestamp_seconds,
                timestamp_label=enc.timestamp_label,
                end_timestamp_label=None,
                timestamp_origin=enc.timestamp_origin,
                related_incident_ids=enc.related_incident_ids,
                source_ids=enc.source_ids,
                encounter_id=enc.encounter_id,
                exclude_encounter_id=enc.encounter_id,
            )
            results.append(
                ManagedEncounterResponse(
                    encounter=enc,
                    validation=validation,
                    message="Loaded curated encounter record.",
                )
            )
        return results

    def _validate_encounter_fields(
        self,
        *,
        match_id: str,
        sport_id: Optional[str],
        involved_teams: list[str],
        involved_players: list[str],
        timestamp_seconds: Optional[int],
        end_timestamp_seconds: Optional[int],
        timestamp_label: Optional[str],
        end_timestamp_label: Optional[str],
        timestamp_origin: str,
        related_incident_ids: list[str],
        source_ids: list[str],
        encounter_id: Optional[str] = None,
        exclude_encounter_id: Optional[str] = None,
    ) -> EncounterValidationResult:
        errors: list[str] = []
        warnings: list[str] = []

        match = self.kb.matches_by_id.get(match_id)
        if match is None:
            errors.append(f"Match '{match_id}' does not exist.")
            return EncounterValidationResult(valid=False, errors=errors)

        tournament = (
            self.kb.tournaments_by_id.get(match.tournament_id)
            if match.tournament_id
            else None
        )
        expected_sport_raw = match.sport_id or (tournament.sport_id if tournament else None)
        resolved_match_sport = (
            self.kb.resolve_sport_id(expected_sport_raw) if expected_sport_raw else None
        )

        resolved_sport: Optional[str] = resolved_match_sport
        if sport_id:
            req_sport = self.kb.resolve_sport_id(sport_id)
            if req_sport is None:
                errors.append(f"Sport '{sport_id}' does not exist in the knowledge base.")
            elif resolved_match_sport and req_sport != resolved_match_sport:
                errors.append(
                    f"Encounter sport '{req_sport}' does not match match sport '{resolved_match_sport}'."
                )
            else:
                resolved_sport = req_sport
        elif resolved_sport is None:
            errors.append(f"Could not determine sport_id for match '{match_id}'.")

        # Validate teams & players
        if not involved_teams and not involved_players:
            errors.append("Encounter must specify at least one involved team or player.")

        resolved_teams: list[str] = []
        for tq in involved_teams:
            tid = self.kb.resolve_team_id(tq)
            if tid is None:
                errors.append(f"Team '{tq}' does not exist in the knowledge base.")
                continue
            team_rec = self.kb.teams_by_id[tid]
            if resolved_sport and team_rec.sport_id != resolved_sport:
                errors.append(
                    f"Team '{team_rec.name}' belongs to sport '{team_rec.sport_id}', expected '{resolved_sport}'."
                )
            if match.team_ids and tid not in match.team_ids:
                errors.append(
                    f"Team '{team_rec.name}' is not a registered participant of match '{match_id}'."
                )
            if tid not in resolved_teams:
                resolved_teams.append(tid)

        resolved_players: list[str] = []
        for pq in involved_players:
            pid = self.kb.resolve_person_id(pq)
            if pid is None:
                errors.append(f"Player '{pq}' does not exist in the knowledge base.")
                continue
            person_rec = self.kb.people_by_id[pid]
            if resolved_sport and person_rec.sport_id and person_rec.sport_id != resolved_sport:
                errors.append(
                    f"Player '{person_rec.name}' belongs to sport '{person_rec.sport_id}', expected '{resolved_sport}'."
                )
            if match.player_ids and pid not in match.player_ids:
                errors.append(
                    f"Player '{person_rec.name}' is not listed among match '{match_id}' participants."
                )
            if (
                match.team_ids
                and person_rec.associated_teams
                and not any(tid in match.team_ids for tid in person_rec.associated_teams)
            ):
                errors.append(
                    f"Player '{person_rec.name}' is not associated with any participating team in match '{match_id}'."
                )
            if pid not in resolved_players:
                resolved_players.append(pid)

        # Validate timestamps & match duration bounds
        norm_start_ts: Optional[int] = timestamp_seconds
        norm_end_ts: Optional[int] = end_timestamp_seconds
        norm_label: Optional[str] = timestamp_label.strip() if timestamp_label else None

        if norm_start_ts is not None and norm_start_ts < 0:
            errors.append("Start timestamp cannot be negative.")

        if norm_label is not None:
            try:
                parsed_label_ts = parse_timestamp_label(norm_label)
                if norm_start_ts is not None and parsed_label_ts != norm_start_ts:
                    errors.append(
                        f"timestamp_label '{norm_label}' ({parsed_label_ts}s) does not match timestamp_seconds ({norm_start_ts}s)."
                    )
                elif norm_start_ts is None:
                    norm_start_ts = parsed_label_ts
            except ValueError as exc:
                errors.append(str(exc))

        if norm_start_ts is None:
            errors.append("A valid start timestamp_seconds or timestamp_label (MM:SS / HH:MM:SS) is required.")
        elif norm_label is None and norm_start_ts >= 0:
            norm_label = format_timestamp_seconds(norm_start_ts)

        if end_timestamp_label is not None and end_timestamp_label.strip():
            try:
                parsed_end = parse_timestamp_label(end_timestamp_label)
                if norm_end_ts is not None and parsed_end != norm_end_ts:
                    errors.append(
                        f"end_timestamp_label '{end_timestamp_label}' does not match end_timestamp_seconds ({norm_end_ts}s)."
                    )
                elif norm_end_ts is None:
                    norm_end_ts = parsed_end
            except ValueError as exc:
                errors.append(str(exc))

        if norm_end_ts is not None:
            if norm_end_ts < 0:
                errors.append("End timestamp cannot be negative.")
            elif norm_start_ts is not None and norm_end_ts < norm_start_ts:
                errors.append("End timestamp cannot be earlier than start timestamp.")

        duration = match.duration_seconds or (
            match.video.duration_seconds if match.video else None
        )
        seg_start = match.video.segment_start_seconds if match.video else None
        seg_end = match.video.segment_end_seconds if match.video else None

        if norm_start_ts is not None and norm_start_ts >= 0:
            if duration is not None:
                if norm_start_ts > duration:
                    errors.append(
                        f"Start timestamp ({norm_start_ts}s) exceeds match duration ({duration}s)."
                    )
                if norm_end_ts is not None and norm_end_ts > duration:
                    errors.append(
                        f"End timestamp ({norm_end_ts}s) exceeds match duration ({duration}s)."
                    )
            elif seg_end is not None:
                if norm_start_ts > seg_end:
                    errors.append(
                        f"Start timestamp ({norm_start_ts}s) exceeds broadcast segment end ({seg_end}s)."
                    )
                if seg_start is not None and norm_start_ts < seg_start:
                    errors.append(
                        f"Start timestamp ({norm_start_ts}s) precedes broadcast segment start ({seg_start}s)."
                    )
                if norm_end_ts is not None and norm_end_ts > seg_end:
                    errors.append(
                        f"End timestamp ({norm_end_ts}s) exceeds broadcast segment end ({seg_end}s)."
                    )

        # Validate incidents & source references
        for iid in related_incident_ids:
            inc = self.kb.incidents_by_id.get(iid)
            if inc is None:
                errors.append(f"Linked incident '{iid}' does not exist in the knowledge base.")
                continue
            if resolved_sport and inc.sport_id != resolved_sport:
                errors.append(
                    f"Linked incident '{iid}' belongs to sport '{inc.sport_id}', not '{resolved_sport}'."
                )
            if not inc.source_ids or not any(
                sid in self.kb.sources_by_id for sid in inc.source_ids
            ):
                warnings.append(
                    f"Linked incident '{iid}' has no resolved source record in sources.json."
                )

        for sid in source_ids:
            if sid not in self.kb.sources_by_id:
                errors.append(f"Source reference '{sid}' does not exist in sources.json.")

        # Validate duplicate encounter
        if encounter_id and exclude_encounter_id is None and any(
            e.encounter_id == encounter_id for e in self.kb.encounters
        ):
            errors.append(f"Encounter ID '{encounter_id}' already exists.")

        new_participants = (frozenset(resolved_teams), frozenset(resolved_players))
        if any(new_participants) and norm_start_ts is not None:
            for existing in self.kb.encounters:
                if exclude_encounter_id and existing.encounter_id == exclude_encounter_id:
                    continue
                if existing.match_id != match_id or existing.curation_status == "rejected":
                    continue
                existing_participants = (
                    frozenset(existing.involved_teams),
                    frozenset(existing.involved_players),
                )
                if existing_participants == new_participants and existing.timestamp_seconds is not None:
                    if abs(existing.timestamp_seconds - norm_start_ts) <= 15:
                        errors.append(
                            f"Duplicate encounter detected: '{existing.encounter_id}' already covers the same participants near {existing.timestamp_seconds}s."
                        )
                        break

        # Check documented rivalry history availability
        has_rivalry_history = bool(related_incident_ids)
        if not has_rivalry_history and resolved_sport and (resolved_teams or resolved_players):
            preview_match = self.matcher.match_encounter(
                EncounterMatchRequest(
                    sport_id=resolved_sport,
                    match_id=match_id,
                    involved_teams=resolved_teams,
                    involved_players=resolved_players,
                ),
                use_gemini_story=False,
            )
            has_rivalry_history = preview_match.show_card

        if not has_rivalry_history:
            warnings.append(
                "No documented rivalry history found for these participants; encounter will be flagged without a story card."
            )

        if timestamp_origin != "manual_curated":
            warnings.append(
                "Timestamp is marked as automatically obtained; verify manually before approving."
            )

        return EncounterValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            has_rivalry_history=has_rivalry_history,
            resolved_sport_id=resolved_sport,
            resolved_team_ids=resolved_teams,
            resolved_player_ids=resolved_players,
            normalized_timestamp_seconds=norm_start_ts,
            normalized_end_timestamp_seconds=norm_end_ts,
            normalized_timestamp_label=norm_label,
        )

    def validate_encounter_by_id(self, encounter_id: str) -> EncounterValidationResult:
        enc = next(
            (e for e in self.kb.encounters if e.encounter_id == encounter_id),
            None,
        )
        if enc is None:
            raise KeyError(f"Encounter '{encounter_id}' not found.")
        return self._validate_encounter_fields(
            match_id=enc.match_id,
            sport_id=enc.sport_id,
            involved_teams=enc.involved_teams,
            involved_players=enc.involved_players,
            timestamp_seconds=enc.timestamp_seconds,
            end_timestamp_seconds=enc.end_timestamp_seconds,
            timestamp_label=enc.timestamp_label,
            end_timestamp_label=None,
            timestamp_origin=enc.timestamp_origin,
            related_incident_ids=enc.related_incident_ids,
            source_ids=enc.source_ids,
            encounter_id=enc.encounter_id,
            exclude_encounter_id=enc.encounter_id,
        )

    def create_encounter(self, payload: EncounterCreateRequest) -> ManagedEncounterResponse:
        requested_id = _slugify(payload.encounter_id) if payload.encounter_id else None
        validation = self._validate_encounter_fields(
            match_id=payload.match_id,
            sport_id=payload.sport_id,
            involved_teams=payload.involved_teams,
            involved_players=payload.involved_players,
            timestamp_seconds=payload.timestamp_seconds,
            end_timestamp_seconds=payload.end_timestamp_seconds,
            timestamp_label=payload.timestamp_label,
            end_timestamp_label=payload.end_timestamp_label,
            timestamp_origin=payload.timestamp_origin,
            related_incident_ids=payload.related_incident_ids,
            source_ids=payload.source_ids,
            encounter_id=requested_id,
        )
        if not validation.valid:
            msg = "; ".join(validation.errors)
            if any("already exists" in err or "Duplicate encounter" in err for err in validation.errors):
                raise ConflictError(msg)
            raise ValueError(msg)

        match = self.kb.matches_by_id[payload.match_id]
        tournament = (
            self.kb.tournaments_by_id.get(match.tournament_id)
            if match.tournament_id
            else None
        )
        existing_ids = {e.encounter_id for e in self.kb.encounters}
        if requested_id:
            enc_id = requested_id
        else:
            team_slug = "-".join(validation.resolved_team_ids[:2]) or "encounter"
            enc_id = _slugify(
                f"enc-{payload.match_id}-{team_slug}-{validation.normalized_timestamp_seconds}"
            )
            while enc_id in existing_ids:
                enc_id = f"{enc_id}-{uuid.uuid4().hex[:4]}"

        ts_label = validation.normalized_timestamp_label
        end_ts = validation.normalized_end_timestamp_seconds
        ts_display = (
            f"{ts_label} - {format_timestamp_seconds(end_ts)}"
            if end_ts is not None and ts_label
            else ts_label
        )

        # New encounters enter the curation queue as pending review
        record = MatchEncounterRecord(
            encounter_id=enc_id,
            sport_id=validation.resolved_sport_id or "",
            tournament_id=match.tournament_id,
            tournament_name=(tournament.stage or tournament.name) if tournament else match.tournament,
            match_id=payload.match_id,
            match_label=match.match_label,
            involved_teams=validation.resolved_team_ids,
            involved_players=validation.resolved_player_ids,
            timestamp=ts_display,
            timestamp_seconds=validation.normalized_timestamp_seconds,
            end_timestamp_seconds=end_ts,
            timestamp_label=ts_label,
            is_curated_manual_timestamp=(payload.timestamp_origin == "manual_curated"),
            timestamp_origin=payload.timestamp_origin,
            related_incident_ids=list(dict.fromkeys(payload.related_incident_ids)),
            source_ids=list(dict.fromkeys(payload.source_ids)),
            curation_status="pending",
            no_story_reason=(
                payload.no_story_reason.strip()
                if payload.no_story_reason
                else (
                    None
                    if validation.has_rivalry_history
                    else "No documented rivalry history recorded yet."
                )
            ),
            created_at=_utc_now_iso(),
        )

        data, items = self._read_json_list("encounters.json", "encounters")
        items.append(record.model_dump())
        self._write_json_file("encounters.json", data)
        self._refresh_runtime_state()

        return ManagedEncounterResponse(
            encounter=record,
            validation=validation,
            message=f"Encounter '{enc_id}' validated and queued as pending review.",
        )

    def review_encounter(
        self,
        encounter_id: str,
        action: str,
        review_notes: Optional[str] = None,
    ) -> ManagedEncounterResponse:
        data, items = self._read_json_list("encounters.json", "encounters")
        target_idx = next(
            (i for i, item in enumerate(items) if item.get("encounter_id") == encounter_id),
            None,
        )
        if target_idx is None:
            raise KeyError(f"Encounter '{encounter_id}' not found.")

        current = MatchEncounterRecord(**items[target_idx])
        action_norm = action.strip().lower()
        if action_norm not in {"approve", "reject"}:
            raise ValueError("Review action must be 'approve' or 'reject'.")

        if action_norm == "approve":
            if current.curation_status == "rejected":
                raise ValueError("Rejected encounters cannot be approved.")

            validation = self._validate_encounter_fields(
                match_id=current.match_id,
                sport_id=current.sport_id,
                involved_teams=current.involved_teams,
                involved_players=current.involved_players,
                timestamp_seconds=current.timestamp_seconds,
                end_timestamp_seconds=current.end_timestamp_seconds,
                timestamp_label=current.timestamp_label,
                end_timestamp_label=None,
                timestamp_origin=current.timestamp_origin,
                related_incident_ids=current.related_incident_ids,
                source_ids=current.source_ids,
                encounter_id=current.encounter_id,
                exclude_encounter_id=current.encounter_id,
            )
            if not validation.valid:
                raise ValueError("; ".join(validation.errors))

            updated = current.model_copy(
                update={
                    "curation_status": "approved",
                    "reviewed_at": _utc_now_iso(),
                    "review_notes": review_notes.strip() if review_notes else current.review_notes,
                }
            )
            items[target_idx] = updated.model_dump()
            self._write_json_file("encounters.json", data)
            self._refresh_runtime_state()

            preview = self.matcher.match_encounter(
                EncounterMatchRequest(encounter_id=encounter_id),
                use_gemini_story=False,
            )
            return ManagedEncounterResponse(
                encounter=updated,
                validation=validation,
                message=f"Encounter '{encounter_id}' approved and published to the match timeline.",
                timeline_preview=preview,
            )

        updated = current.model_copy(
            update={
                "curation_status": "rejected",
                "reviewed_at": _utc_now_iso(),
                "review_notes": review_notes.strip() if review_notes else current.review_notes,
            }
        )
        items[target_idx] = updated.model_dump()
        self._write_json_file("encounters.json", data)
        self._refresh_runtime_state()

        validation = EncounterValidationResult(valid=False, errors=[], warnings=["Encounter rejected."])
        return ManagedEncounterResponse(
            encounter=updated,
            validation=validation,
            message=f"Encounter '{encounter_id}' rejected and excluded from the public timeline.",
        )

    def link_incidents_to_encounter(
        self,
        encounter_id: str,
        incident_ids: list[str],
        source_ids: Optional[list[str]] = None,
    ) -> ManagedEncounterResponse:
        """Updates incident/source links on an encounter and refreshes cached story cards."""
        data, items = self._read_json_list("encounters.json", "encounters")
        target_idx = next(
            (i for i, item in enumerate(items) if item.get("encounter_id") == encounter_id),
            None,
        )
        if target_idx is None:
            raise KeyError(f"Encounter '{encounter_id}' not found.")

        current = MatchEncounterRecord(**items[target_idx])
        merged_incidents = list(dict.fromkeys([*current.related_incident_ids, *incident_ids]))
        merged_sources = list(
            dict.fromkeys([*current.source_ids, *(source_ids or [])])
        )

        validation = self._validate_encounter_fields(
            match_id=current.match_id,
            sport_id=current.sport_id,
            involved_teams=current.involved_teams,
            involved_players=current.involved_players,
            timestamp_seconds=current.timestamp_seconds,
            end_timestamp_seconds=current.end_timestamp_seconds,
            timestamp_label=current.timestamp_label,
            end_timestamp_label=None,
            timestamp_origin=current.timestamp_origin,
            related_incident_ids=merged_incidents,
            source_ids=merged_sources,
            encounter_id=current.encounter_id,
            exclude_encounter_id=current.encounter_id,
        )
        if not validation.valid:
            raise ValueError("; ".join(validation.errors))

        updated = current.model_copy(
            update={
                "related_incident_ids": merged_incidents,
                "source_ids": merged_sources,
                "no_story_reason": None if validation.has_rivalry_history else current.no_story_reason,
            }
        )
        items[target_idx] = updated.model_dump()
        self._write_json_file("encounters.json", data)
        self._refresh_runtime_state()

        preview = self.matcher.match_encounter(
            EncounterMatchRequest(encounter_id=encounter_id),
            use_gemini_story=False,
        )
        return ManagedEncounterResponse(
            encounter=updated,
            validation=validation,
            message=f"Updated incident links on '{encounter_id}' and refreshed story cache.",
            timeline_preview=preview,
        )
