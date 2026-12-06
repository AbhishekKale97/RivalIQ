import asyncio
import ipaddress
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse, urlunparse

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .config import Settings
from .gemini_service import (
    FALLBACK_GEMINI_MODELS,
    RETRYABLE_HTTP_STATUSES,
    _build_candidate_models,
    _sanitize_error,
)
from .ingestion_models import (
    CandidateActionResponse,
    CandidateIncident,
    CandidateListResponse,
    SourceIngestionRequest,
    SourceIngestionResponse,
)
from .universal_kb_service import UniversalKnowledgeBaseService
from .universal_models import (
    ATTRIBUTION_TO_STATUS,
    IncidentRecord,
    PersonRecord,
    SourceRecord,
    SportRecord,
    TeamRecord,
)

logger = logging.getLogger("rivaliq.ingestion")

EXTRACTION_SYSTEM_PROMPT = """You are RivalIQ's source extraction engine for sports and esports rivalries.
Extract ONLY documented rivalry-related incidents that appear explicitly in the supplied source text.

STRICT GROUNDING RULES:
1. NEVER invent quotes, match events, dates, player statements, team affiliations, or rivalry details.
2. Only extract incidents explicitly supported by the supplied text. If the article contains no rivalry/confrontation/interview/banter/dispute incidents, return {"incidents": []}.
3. "exact_quotation" MUST be copied verbatim (character-for-character) from the source text, or set to null if no exact quote is present.
4. NEVER label an allegation, opinion, interview statement, social post claim, or proposal as "verified_fact". Use:
   - "reported_event" ("Reported event") for documented match events or published events
   - "attributed_claim" ("Attributed claim") for statements, quotes, allegations, banter, or opinions attributed to a person/team
   - "attributed_proposal" ("Attributed proposal") for informal proposals/understandings
   - "unverified_information" ("Unverified information") for unconfirmed rumors
   - "verified_fact" ("Verified fact") ONLY for indisputable official metadata explicitly confirmed in the source
5. Set "incident_date" and "publication_date" to ISO YYYY-MM-DD (or exact date string) ONLY if explicitly stated in the source; otherwise null.
6. Works for any sport or game (e.g., bgmi, cricket, valorant, cs2).

Return valid JSON matching:
{
  "incidents": [
    {
      "sport_id": "lowercase slug e.g. bgmi or cricket",
      "sport_name": "Human readable sport name",
      "sport_category": "esports or traditional_sports",
      "title": "Concise factual headline",
      "incident_type": "territorial_dispute | interview_statement | livestream_statement | social_media_post | match_confrontation | banter | controversy | informal_proposal",
      "short_summary": "1-2 concise grounded sentences",
      "detailed_context": "2-3 concise grounded sentences with only facts from the source",
      "involved_teams": ["Team Name"],
      "involved_people": ["Player/Person Name"],
      "incident_date": null,
      "publication_date": null,
      "exact_quotation": null,
      "attribution": "Who made the claim or statement, or null if reported event",
      "attribution_type": "reported_event | attributed_claim | attributed_proposal | verified_fact | unverified_information"
    }
  ]
}
"""


class _HTMLContentExtractor(HTMLParser):
    """Lightweight HTML parser extracting title, meta fields, and visible body text."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        if tag_l in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag_l == "title":
            self._in_title = True
        if tag_l == "meta":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            key = (attr_map.get("property") or attr_map.get("name") or "").strip().lower()
            val = attr_map.get("content", "").strip()
            if key and val and key not in self.meta:
                self.meta[key] = val

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag_l == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self.text_parts.append(cleaned)


def normalize_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", parsed.query, ""))


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "entity"


def _normalize_for_quote_check(text: str) -> str:
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    return " ".join(text.split()).lower()


def _is_blocked_host(hostname: Optional[str]) -> bool:
    if not hostname:
        return True
    host_l = hostname.lower()
    if host_l in {"localhost", "0.0.0.0"} or host_l.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host_l)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    except ValueError:
        return False


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


FetcherFn = Callable[[str], Awaitable[dict]]


class KnowledgeIngestionService:
    """Fetches accessible URLs, extracts candidate rivalry incidents via Gemini,
    holds them in a pending review queue, and persists only approved records.
    """

    def __init__(
        self,
        settings: Settings,
        universal_kb: UniversalKnowledgeBaseService,
        fetcher: Optional[FetcherFn] = None,
        on_kb_updated: Optional[Callable[[], None]] = None,
    ) -> None:
        self.settings = settings
        self.kb = universal_kb
        self.pending_file = self.kb.kb_dir / "pending_ingestion.json"
        self._custom_fetcher = fetcher
        self._on_kb_updated = on_kb_updated
        self._ensure_pending_file()

    def _ensure_pending_file(self) -> None:
        if not self.pending_file.exists():
            self._write_json(
                self.pending_file,
                {"schema_version": "1.0", "submissions": [], "candidates": []},
            )

    def _read_json(self, path: Path) -> dict:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write_json(self, path: Path, payload: dict) -> None:
        with path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    def _load_pending_store(self) -> dict:
        self._ensure_pending_file()
        return self._read_json(self.pending_file)

    async def _default_fetch_url(self, url: str) -> dict:
        parsed = urlparse(url.strip())
        if parsed.scheme.lower() not in {"http", "https"}:
            return {
                "accessible": False,
                "access_status": "invalid_url",
                "error_message": "Only http:// and https:// URLs are supported.",
            }
        if _is_blocked_host(parsed.hostname):
            return {
                "accessible": False,
                "access_status": "blocked_host",
                "error_message": "Private, local, or metadata host URLs are blocked for security.",
            }

        headers = {
            "User-Agent": "RivalIQ-IngestionBot/1.0 (+https://rivaliq.local)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
        }
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=12.0) as client:
                resp = await client.get(url.strip(), headers=headers)
        except httpx.TimeoutException:
            return {
                "accessible": False,
                "access_status": "timeout",
                "error_message": "Timed out while trying to reach the source URL.",
            }
        except httpx.HTTPError as exc:
            return {
                "accessible": False,
                "access_status": "unreachable",
                "error_message": f"Could not reach source URL ({type(exc).__name__}).",
            }

        if resp.status_code >= 400:
            return {
                "accessible": False,
                "access_status": f"http_{resp.status_code}",
                "error_message": f"Source URL returned HTTP {resp.status_code} and could not be accessed.",
            }

        content_type = (resp.headers.get("content-type") or "").lower()
        if "text/html" not in content_type and "text/plain" not in content_type and "application/xhtml" not in content_type:
            return {
                "accessible": False,
                "access_status": "unsupported_content_type",
                "error_message": f"Unsupported content type '{content_type or 'unknown'}' (expected HTML or plain text).",
            }

        raw_body = resp.text or ""
        if "text/plain" in content_type:
            text_content = " ".join(raw_body.split())
            page_title = parsed.netloc
            publisher = parsed.netloc
            pub_date = None
        else:
            parser = _HTMLContentExtractor()
            parser.feed(raw_body)
            page_title = " ".join(parser.title_parts).strip() or parser.meta.get("og:title") or parsed.netloc
            publisher = (
                parser.meta.get("og:site_name")
                or parser.meta.get("publisher")
                or parsed.netloc
            )
            pub_date = (
                parser.meta.get("article:published_time")
                or parser.meta.get("date")
                or parser.meta.get("pubdate")
                or None
            )
            if pub_date and len(pub_date) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", pub_date):
                pub_date = pub_date[:10]
            text_content = " ".join(parser.text_parts)

        if len(text_content) < 60:
            return {
                "accessible": False,
                "access_status": "empty_or_js_gated",
                "error_message": "The URL returned too little readable text (it may require JavaScript rendering or block automated access).",
            }

        return {
            "accessible": True,
            "access_status": "fetched",
            "final_url": str(resp.url),
            "title": page_title,
            "publisher": publisher,
            "publication_date": pub_date,
            "text": text_content[:12000],
        }

    def _find_duplicate_source(self, normalized_url: str) -> Optional[str]:
        for src in self.kb.sources:
            if src.url and normalize_url(src.url) == normalized_url:
                return f"Source URL already exists in live KB as '{src.source_id}'."
        store = self._load_pending_store()
        for sub in store.get("submissions", []):
            if normalize_url(sub.get("source_url", "")) == normalized_url:
                return f"Source URL was already submitted earlier (submission '{sub['submission_id']}')."
        return None

    def _find_duplicate_incident_warning(
        self,
        title: str,
        short_summary: str,
        involved_teams: list[str],
    ) -> Optional[str]:
        norm_title = re.sub(r"\W+", " ", title.lower()).strip()
        norm_sum = re.sub(r"\W+", " ", short_summary.lower()).strip()
        team_set = {self.kb.resolve_team_id(t) or t.lower() for t in involved_teams}

        for inc in self.kb.incidents:
            inc_title = re.sub(r"\W+", " ", inc.title.lower()).strip()
            inc_sum = re.sub(r"\W+", " ", inc.short_summary.lower()).strip()
            if inc_title == norm_title or inc_sum == norm_sum:
                return f"Matches existing live incident '{inc.incident_id}' ({inc.title})."
            if team_set and team_set == set(inc.involved_teams):
                overlap = set(norm_sum.split()) & set(inc_sum.split())
                if len(overlap) >= 8:
                    return f"Potential overlap with existing live incident '{inc.incident_id}' ({inc.title})."

        store = self._load_pending_store()
        for cand in store.get("candidates", []):
            if cand.get("review_status") == "rejected":
                continue
            cand_title = re.sub(r"\W+", " ", cand.get("title", "").lower()).strip()
            cand_sum = re.sub(r"\W+", " ", cand.get("short_summary", "").lower()).strip()
            if cand_title == norm_title or cand_sum == norm_sum:
                return f"Matches existing pending/approved candidate '{cand['candidate_id']}'."
        return None

    async def _extract_with_gemini(
        self,
        request: SourceIngestionRequest,
        fetched: dict,
    ) -> tuple[str, list[dict], Optional[str]]:
        if not self.settings.gemini_configured:
            return (
                "gemini-not-configured",
                [],
                "GEMINI_API_KEY is not configured; Gemini is required for source incident extraction.",
            )

        user_payload = {
            "source_url": fetched.get("final_url") or request.source_url,
            "page_title": fetched.get("title"),
            "publisher_hint": request.publisher or fetched.get("publisher"),
            "source_type_hint": request.source_type,
            "sport_hint": request.sport_hint,
            "publication_date_meta": fetched.get("publication_date"),
            "curator_notes": request.notes,
            "source_text": fetched.get("text", ""),
        }

        try:
            client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=15000),
            )
            candidate_models = _build_candidate_models(self.settings.gemini_model)
            response = None
            active_model = self.settings.gemini_model

            for idx, model_name in enumerate(candidate_models):
                try:
                    logger.info("Running Gemini source extraction (model=%s)", model_name)
                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=json.dumps(user_payload, indent=2),
                        config=types.GenerateContentConfig(
                            system_instruction=EXTRACTION_SYSTEM_PROMPT,
                            temperature=0.0,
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
                        "Gemini extraction error on model=%s | http_status=%s | error=%s",
                        model_name,
                        http_status,
                        err_str,
                    )
                    if is_retryable and idx < len(candidate_models) - 1:
                        await asyncio.sleep(0.35)
                        continue
                    raise

            if response is None:
                return "error", [], "No response returned from Gemini extraction."

            raw_text = (response.text or "").strip()
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)
            parsed = json.loads(raw_text)
            incidents = parsed.get("incidents", [])
            if not isinstance(incidents, list):
                incidents = []
            return f"gemini ({active_model})", incidents, None
        except Exception as exc:
            safe_err = _sanitize_error(exc)
            logger.warning("Gemini source extraction failed (%s): %s", type(exc).__name__, safe_err)
            return "error", [], f"Gemini extraction failed: {safe_err}"

    async def ingest_source(self, request: SourceIngestionRequest) -> SourceIngestionResponse:
        submission_id = f"sub-{uuid.uuid4().hex[:10]}"
        clean_url = request.source_url.strip()

        dup_source_msg = self._find_duplicate_source(normalize_url(clean_url))
        if dup_source_msg:
            return SourceIngestionResponse(
                submission_id=submission_id,
                source_url=clean_url,
                accessible=False,
                access_status="duplicate_source",
                error_message=dup_source_msg,
                extraction_mode="skipped",
                extracted_count=0,
                candidates=[],
            )

        fetcher = self._custom_fetcher or self._default_fetch_url
        fetched = await fetcher(clean_url)

        if not fetched.get("accessible"):
            return SourceIngestionResponse(
                submission_id=submission_id,
                source_url=clean_url,
                accessible=False,
                access_status=fetched.get("access_status", "unreachable"),
                error_message=fetched.get("error_message", "Source URL could not be accessed."),
                extraction_mode="skipped",
                extracted_count=0,
                candidates=[],
            )

        extraction_mode, raw_incidents, extract_err = await self._extract_with_gemini(
            request, fetched
        )
        if extract_err:
            return SourceIngestionResponse(
                submission_id=submission_id,
                source_url=fetched.get("final_url") or clean_url,
                accessible=True,
                access_status=fetched.get("access_status", "fetched"),
                error_message=extract_err,
                extraction_mode=extraction_mode,
                extracted_count=0,
                candidates=[],
            )

        normalized_source_text = _normalize_for_quote_check(fetched.get("text", ""))
        now_iso = _utc_now_iso()
        final_url = fetched.get("final_url") or clean_url
        publisher = (request.publisher or fetched.get("publisher") or "Unknown Publisher").strip()
        source_title = (fetched.get("title") or final_url).strip()
        source_type = (request.source_type or "article").strip()
        meta_pub_date = fetched.get("publication_date")

        built_candidates: list[CandidateIncident] = []
        for item in raw_incidents:
            if not isinstance(item, dict):
                continue

            raw_attr_type = str(item.get("attribution_type", "reported_event")).strip()
            if raw_attr_type not in ATTRIBUTION_TO_STATUS:
                raw_attr_type = "unverified_information"

            # Enforce safety: claims/allegations/proposals with an attribution speaker cannot be verified_fact
            attribution_speaker = item.get("attribution")
            if attribution_speaker and raw_attr_type == "verified_fact":
                raw_attr_type = "attributed_claim"

            verification_status = ATTRIBUTION_TO_STATUS[raw_attr_type]

            # Programmatically verify exact_quotation appears verbatim in the fetched source text
            raw_quote = item.get("exact_quotation")
            verified_quote: Optional[str] = None
            if isinstance(raw_quote, str) and raw_quote.strip():
                norm_q = _normalize_for_quote_check(raw_quote)
                if len(norm_q) >= 8 and norm_q in normalized_source_text:
                    verified_quote = raw_quote.strip()

            sport_id = _slugify(str(item.get("sport_id") or request.sport_hint or "esports"))
            sport_name = str(item.get("sport_name") or sport_id.upper()).strip()
            sport_category = str(item.get("sport_category") or "esports").strip()
            title = str(item.get("title") or "").strip()
            short_summary = str(item.get("short_summary") or "").strip()
            detailed_context = str(item.get("detailed_context") or short_summary).strip()

            if not title or not short_summary:
                continue

            involved_teams = [
                str(t).strip() for t in (item.get("involved_teams") or []) if str(t).strip()
            ]
            involved_people = [
                str(p).strip() for p in (item.get("involved_people") or []) if str(p).strip()
            ]
            dup_warning = self._find_duplicate_incident_warning(
                title, short_summary, involved_teams
            )

            candidate = CandidateIncident(
                candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
                submission_id=submission_id,
                review_status="pending",
                sport_id=sport_id,
                sport_name=sport_name,
                sport_category=sport_category,
                title=title,
                incident_type=str(item.get("incident_type") or "reported_event").strip(),
                short_summary=short_summary,
                detailed_context=detailed_context,
                involved_teams=involved_teams,
                involved_people=involved_people,
                incident_date=item.get("incident_date") or None,
                publication_date=item.get("publication_date") or meta_pub_date or None,
                exact_quotation=verified_quote,
                source_url=final_url,
                publisher=publisher,
                source_title=source_title,
                source_type=source_type,
                attribution=str(attribution_speaker).strip() if attribution_speaker else None,
                attribution_type=raw_attr_type,
                verification_status=verification_status,
                duplicate_warning=dup_warning,
                created_at=now_iso,
            )
            built_candidates.append(candidate)

        store = self._load_pending_store()
        store.setdefault("submissions", []).append(
            {
                "submission_id": submission_id,
                "source_url": final_url,
                "publisher": publisher,
                "source_title": source_title,
                "created_at": now_iso,
                "extracted_count": len(built_candidates),
            }
        )
        store.setdefault("candidates", []).extend(
            [c.model_dump() for c in built_candidates]
        )
        self._write_json(self.pending_file, store)

        return SourceIngestionResponse(
            submission_id=submission_id,
            source_url=final_url,
            accessible=True,
            access_status=fetched.get("access_status", "fetched"),
            error_message=None,
            extraction_mode=extraction_mode,
            extracted_count=len(built_candidates),
            candidates=built_candidates,
        )

    def list_candidates(self, review_status: Optional[str] = None) -> CandidateListResponse:
        store = self._load_pending_store()
        all_candidates = [CandidateIncident(**c) for c in store.get("candidates", [])]

        pending_count = sum(1 for c in all_candidates if c.review_status == "pending")
        approved_count = sum(1 for c in all_candidates if c.review_status == "approved")
        rejected_count = sum(1 for c in all_candidates if c.review_status == "rejected")

        if review_status:
            filtered = [c for c in all_candidates if c.review_status == review_status]
        else:
            filtered = all_candidates

        # Show newest first
        filtered = list(reversed(filtered))
        return CandidateListResponse(
            total=len(filtered),
            pending_count=pending_count,
            approved_count=approved_count,
            rejected_count=rejected_count,
            candidates=filtered,
        )

    def _ensure_sport_persisted(self, cand: CandidateIncident) -> str:
        existing_sport = self.kb.resolve_sport_id(cand.sport_id) or self.kb.resolve_sport_id(
            cand.sport_name
        )
        if existing_sport:
            return existing_sport

        sports_path = self.kb.kb_dir / "sports.json"
        data = self._read_json(sports_path)
        new_sport = SportRecord(
            sport_id=cand.sport_id,
            name=cand.sport_name,
            category=cand.sport_category,
        )
        data.setdefault("sports", []).append(new_sport.model_dump())
        self._write_json(sports_path, data)
        self.kb.reload()
        return new_sport.sport_id

    def _ensure_teams_persisted(self, team_names: list[str], sport_id: str) -> list[str]:
        teams_path = self.kb.kb_dir / "teams.json"
        data = self._read_json(teams_path)
        existing_ids = {t["team_id"] for t in data.get("teams", [])}
        resolved_ids: list[str] = []
        changed = False

        for raw_name in team_names:
            existing_id = self.kb.resolve_team_id(raw_name)
            if existing_id:
                if existing_id not in resolved_ids:
                    resolved_ids.append(existing_id)
                continue

            base_slug = _slugify(raw_name)
            candidate_id = f"{sport_id}-{base_slug}" if not base_slug.startswith(f"{sport_id}-") else base_slug
            while candidate_id in existing_ids:
                candidate_id = f"{candidate_id}-{uuid.uuid4().hex[:4]}"

            team_rec = TeamRecord(
                team_id=candidate_id,
                name=raw_name,
                sport_id=sport_id,
                aliases=[raw_name],
            )
            data.setdefault("teams", []).append(team_rec.model_dump())
            existing_ids.add(candidate_id)
            resolved_ids.append(candidate_id)
            changed = True

        if changed:
            self._write_json(teams_path, data)
            self.kb.reload()
        return resolved_ids

    def _ensure_people_persisted(
        self,
        person_names: list[str],
        sport_id: str,
        associated_team_ids: list[str],
    ) -> list[str]:
        people_path = self.kb.kb_dir / "people.json"
        data = self._read_json(people_path)
        existing_ids = {p["person_id"] for p in data.get("people", [])}
        resolved_ids: list[str] = []
        changed = False

        # Only attach associated_teams automatically when a single team is present in the incident
        # so we never guess which of two opposing teams a player belongs to.
        safe_assoc_teams = associated_team_ids if len(associated_team_ids) == 1 else []

        for raw_name in person_names:
            existing_id = self.kb.resolve_person_id(raw_name)
            if existing_id:
                if existing_id not in resolved_ids:
                    resolved_ids.append(existing_id)
                continue

            base_slug = _slugify(raw_name)
            candidate_id = base_slug
            while candidate_id in existing_ids:
                candidate_id = f"{base_slug}-{uuid.uuid4().hex[:4]}"

            person_rec = PersonRecord(
                person_id=candidate_id,
                name=raw_name,
                associated_teams=safe_assoc_teams,
                sport_id=sport_id,
                aliases=[raw_name],
            )
            data.setdefault("people", []).append(person_rec.model_dump())
            existing_ids.add(candidate_id)
            resolved_ids.append(candidate_id)
            changed = True

        if changed:
            self._write_json(people_path, data)
            self.kb.reload()
        return resolved_ids

    def _ensure_source_persisted(self, cand: CandidateIncident) -> str:
        norm_url = normalize_url(cand.source_url)
        for existing_src in self.kb.sources:
            if existing_src.url and normalize_url(existing_src.url) == norm_url:
                return existing_src.source_id

        sources_path = self.kb.kb_dir / "sources.json"
        data = self._read_json(sources_path)
        existing_ids = {s["source_id"] for s in data.get("sources", [])}
        source_id = f"src-{_slugify(cand.publisher)[:24]}-{uuid.uuid4().hex[:6]}"
        while source_id in existing_ids:
            source_id = f"src-{uuid.uuid4().hex[:8]}"

        src_rec = SourceRecord(
            source_id=source_id,
            source_type=cand.source_type,
            source_origin="original_external",
            publisher=cand.publisher,
            title=cand.source_title,
            url=cand.source_url,
            publication_date=cand.publication_date,
        )
        data.setdefault("sources", []).append(src_rec.model_dump())
        self._write_json(sources_path, data)
        self.kb.reload()
        return source_id

    def approve_candidate(self, candidate_id: str) -> CandidateActionResponse:
        store = self._load_pending_store()
        candidates_raw = store.get("candidates", [])
        target_idx = next(
            (idx for idx, c in enumerate(candidates_raw) if c.get("candidate_id") == candidate_id),
            None,
        )
        if target_idx is None:
            raise KeyError(f"Candidate '{candidate_id}' not found.")

        cand = CandidateIncident(**candidates_raw[target_idx])
        if cand.review_status == "approved":
            return CandidateActionResponse(
                candidate=cand,
                persisted=False,
                message="Candidate was already approved.",
                approved_incident_id=cand.approved_incident_id,
            )
        if cand.review_status == "rejected":
            raise ValueError("Rejected candidates cannot be approved directly.")

        # Check duplicate against live incidents before writing
        norm_title = re.sub(r"\W+", " ", cand.title.lower()).strip()
        norm_sum = re.sub(r"\W+", " ", cand.short_summary.lower()).strip()
        for live_inc in self.kb.incidents:
            live_title = re.sub(r"\W+", " ", live_inc.title.lower()).strip()
            live_sum = re.sub(r"\W+", " ", live_inc.short_summary.lower()).strip()
            if live_title == norm_title and live_sum == norm_sum:
                raise ValueError(
                    f"Duplicate incident detected in live knowledge base ('{live_inc.incident_id}')."
                )

        sport_id = self._ensure_sport_persisted(cand)
        team_ids = self._ensure_teams_persisted(cand.involved_teams, sport_id)
        person_ids = self._ensure_people_persisted(cand.involved_people, sport_id, team_ids)
        source_id = self._ensure_source_persisted(cand)

        detailed_text = cand.detailed_context
        if cand.exact_quotation and cand.exact_quotation not in detailed_text:
            quote_note = f' Exact quote: "{cand.exact_quotation}"'
            if cand.attribution:
                quote_note = f' Exact quote ({cand.attribution}): "{cand.exact_quotation}"'
            detailed_text = f"{detailed_text}{quote_note}"

        incidents_path = self.kb.kb_dir / "incidents.json"
        inc_data = self._read_json(incidents_path)
        existing_inc_ids = {i["incident_id"] for i in inc_data.get("incidents", [])}
        new_inc_id = f"inc-{_slugify(cand.title)[:28]}-{uuid.uuid4().hex[:5]}"
        while new_inc_id in existing_inc_ids:
            new_inc_id = f"inc-{uuid.uuid4().hex[:8]}"

        incident_record = IncidentRecord(
            incident_id=new_inc_id,
            title=cand.title,
            sport_id=sport_id,
            incident_type=cand.incident_type,
            short_summary=cand.short_summary,
            detailed_context=detailed_text,
            involved_people=person_ids,
            involved_teams=team_ids,
            incident_date=cand.incident_date,
            source_ids=[source_id],
            attribution_type=cand.attribution_type,
            verification_status=cand.verification_status,
        )
        inc_data.setdefault("incidents", []).append(incident_record.model_dump())
        self._write_json(incidents_path, inc_data)
        self.kb.reload()
        if self._on_kb_updated is not None:
            self._on_kb_updated()

        updated_cand = cand.model_copy(
            update={
                "review_status": "approved",
                "reviewed_at": _utc_now_iso(),
                "approved_incident_id": new_inc_id,
            }
        )
        candidates_raw[target_idx] = updated_cand.model_dump()
        self._write_json(self.pending_file, store)

        return CandidateActionResponse(
            candidate=updated_cand,
            persisted=True,
            message="Incident approved and persisted to the Universal Knowledge Base.",
            approved_incident_id=new_inc_id,
            approved_source_id=source_id,
        )

    def reject_candidate(self, candidate_id: str) -> CandidateActionResponse:
        store = self._load_pending_store()
        candidates_raw = store.get("candidates", [])
        target_idx = next(
            (idx for idx, c in enumerate(candidates_raw) if c.get("candidate_id") == candidate_id),
            None,
        )
        if target_idx is None:
            raise KeyError(f"Candidate '{candidate_id}' not found.")

        cand = CandidateIncident(**candidates_raw[target_idx])
        if cand.review_status == "approved":
            raise ValueError("Already-approved candidates cannot be rejected.")

        updated_cand = cand.model_copy(
            update={
                "review_status": "rejected",
                "reviewed_at": _utc_now_iso(),
            }
        )
        candidates_raw[target_idx] = updated_cand.model_dump()
        self._write_json(self.pending_file, store)

        return CandidateActionResponse(
            candidate=updated_cand,
            persisted=False,
            message="Candidate rejected and kept out of the live knowledge base.",
        )
