import copy
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("rivaliq.storage")

SUPPORTED_DOC_KEYS: tuple[str, ...] = (
    "sports",
    "teams",
    "people",
    "sources",
    "incidents",
    "tournaments",
    "matches",
    "encounters",
    "stories",
    "pending_ingestion",
)

DEFAULT_DOC_PAYLOADS: dict[str, dict[str, Any]] = {
    "pending_ingestion": {"schema_version": "1.0", "submissions": [], "candidates": []},
}


class StorageError(RuntimeError):
    """Raised when persistent knowledge base storage cannot be configured, read, or written."""


def normalize_doc_key(name: str) -> str:
    cleaned = (name or "").strip()
    if cleaned.endswith(".json"):
        cleaned = cleaned[:-5]
    if cleaned not in SUPPORTED_DOC_KEYS:
        raise ValueError(
            f"Unsupported knowledge base document '{name}'. Expected one of: {', '.join(SUPPORTED_DOC_KEYS)}"
        )
    return cleaned


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_error_message(message: str, secret: str = "") -> str:
    text = str(message)
    if secret:
        text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", text, flags=re.I)
    text = re.sub(r"(apikey[\"'\s:=]+)\S+", r"\1[REDACTED]", text, flags=re.I)
    return text


class KnowledgeBaseStorage(Protocol):
    mode: str

    def exists(self, doc_key: str) -> bool: ...

    def read_doc(self, doc_key: str, default: Optional[dict[str, Any]] = None) -> dict[str, Any]: ...

    def write_doc(self, doc_key: str, payload: dict[str, Any]) -> None: ...

    def seed_missing_docs(self, seed_dir: Path) -> list[str]: ...


class LocalKnowledgeBaseStorage:
    """Local filesystem JSON storage backed by a knowledge_base directory."""

    mode = "local"

    def __init__(self, kb_dir: Path) -> None:
        self.kb_dir = Path(kb_dir)

    def _doc_path(self, doc_key: str) -> Path:
        key = normalize_doc_key(doc_key)
        return self.kb_dir / f"{key}.json"

    def exists(self, doc_key: str) -> bool:
        return self._doc_path(doc_key).exists()

    def read_doc(self, doc_key: str, default: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        path = self._doc_path(doc_key)
        if not path.exists():
            if default is not None:
                return copy.deepcopy(default)
            raise FileNotFoundError(f"Knowledge base file not found: {path}")
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError(f"Failed to read local KB document '{path.name}': {exc}") from exc

    def write_doc(self, doc_key: str, payload: dict[str, Any]) -> None:
        path = self._doc_path(doc_key)
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.kb_dir / f".{path.name}.tmp"
        try:
            with tmp_path.open("w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            tmp_path.replace(path)
        except OSError as exc:
            raise StorageError(f"Failed to write local KB document '{path.name}': {exc}") from exc

    def seed_missing_docs(self, seed_dir: Path) -> list[str]:
        return []


class SupabaseKnowledgeBaseStorage:
    """Supabase PostgreSQL storage over PostgREST using the server-side service-role key.

    Never falls back to local storage on failure so write errors surface clearly in production.
    """

    mode = "supabase"
    TABLE_NAME = "knowledge_base_documents"

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        client: Optional[httpx.Client] = None,
    ) -> None:
        clean_url = (supabase_url or "").strip().rstrip("/")
        parsed = urlparse(clean_url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise StorageError(
                "Invalid SUPABASE_URL: must be a valid http:// or https:// URL when KNOWLEDGE_BASE_STORAGE=supabase."
            )

        clean_key = (service_role_key or "").strip()
        if not clean_key or clean_key.lower() in {
            "your_supabase_service_role_key",
            "changeme",
            "replace_me",
        }:
            raise StorageError(
                "SUPABASE_SERVICE_ROLE_KEY is required when KNOWLEDGE_BASE_STORAGE=supabase."
            )

        self.supabase_url = clean_url
        self._service_role_key = clean_key
        self.endpoint = f"{clean_url}/rest/v1/{self.TABLE_NAME}"
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=15.0)

    def __repr__(self) -> str:
        return f"SupabaseKnowledgeBaseStorage(endpoint={self.endpoint!r})"

    def _headers(self, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
        headers = {
            "apikey": self._service_role_key,
            "Authorization": f"Bearer {self._service_role_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        *,
        params: Optional[dict[str, str]] = None,
        json_body: Optional[Any] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> httpx.Response:
        try:
            resp = self._client.request(
                method,
                self.endpoint,
                params=params,
                json=json_body,
                headers=self._headers(extra_headers),
            )
        except httpx.HTTPError as exc:
            safe_err = _sanitize_error_message(f"{type(exc).__name__}: {exc}", self._service_role_key)
            raise StorageError(f"Supabase request failed ({safe_err}).") from exc

        if resp.status_code >= 400:
            body_preview = _sanitize_error_message(resp.text[:300], self._service_role_key)
            raise StorageError(
                f"Supabase returned HTTP {resp.status_code} for {method} {self.TABLE_NAME}: {body_preview}"
            )
        return resp

    def exists(self, doc_key: str) -> bool:
        key = normalize_doc_key(doc_key)
        resp = self._request(
            "GET",
            params={"doc_key": f"eq.{key}", "select": "doc_key"},
        )
        rows = resp.json()
        return isinstance(rows, list) and len(rows) > 0

    def read_doc(self, doc_key: str, default: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        key = normalize_doc_key(doc_key)
        resp = self._request(
            "GET",
            params={"doc_key": f"eq.{key}", "select": "doc_key,content"},
        )
        rows = resp.json()
        if not isinstance(rows, list):
            raise StorageError(f"Unexpected Supabase response format when reading '{key}'.")
        if not rows:
            if default is not None:
                return copy.deepcopy(default)
            raise StorageError(
                f"Supabase knowledge base document '{key}' is missing from '{self.TABLE_NAME}'."
            )
        content = rows[0].get("content")
        if not isinstance(content, dict):
            raise StorageError(f"Supabase document '{key}' has non-object JSON content.")
        return content

    def write_doc(self, doc_key: str, payload: dict[str, Any]) -> None:
        key = normalize_doc_key(doc_key)
        if not isinstance(payload, dict):
            raise StorageError(f"Cannot persist non-object payload for document '{key}'.")
        # Validate JSON serializability locally before issuing network write
        try:
            json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise StorageError(f"Invalid JSON payload for '{key}': {exc}") from exc

        self._request(
            "POST",
            params={"on_conflict": "doc_key"},
            json_body={
                "doc_key": key,
                "content": payload,
                "updated_at": _utc_now_iso(),
            },
            extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def seed_missing_docs(self, seed_dir: Path) -> list[str]:
        seed_path = Path(seed_dir)
        resp = self._request("GET", params={"select": "doc_key"})
        rows = resp.json()
        if not isinstance(rows, list):
            raise StorageError("Unexpected Supabase response format while listing seeded documents.")

        existing_keys = {
            str(row.get("doc_key")) for row in rows if isinstance(row, dict) and row.get("doc_key")
        }

        seeded: list[str] = []
        for key in SUPPORTED_DOC_KEYS:
            if key in existing_keys:
                continue

            local_file = seed_path / f"{key}.json"
            if local_file.exists():
                try:
                    with local_file.open("r", encoding="utf-8") as fh:
                        content = json.load(fh)
                except (OSError, json.JSONDecodeError) as exc:
                    raise StorageError(
                        f"Failed to read local seed file '{local_file.name}': {exc}"
                    ) from exc
            elif key in DEFAULT_DOC_PAYLOADS:
                content = copy.deepcopy(DEFAULT_DOC_PAYLOADS[key])
            else:
                raise StorageError(
                    f"Cannot seed missing Supabase document '{key}': local seed file '{local_file}' does not exist."
                )

            self._request(
                "POST",
                params={"on_conflict": "doc_key"},
                json_body={
                    "doc_key": key,
                    "content": content,
                    "updated_at": _utc_now_iso(),
                },
                extra_headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
            )
            seeded.append(key)

        if seeded:
            logger.info("Seeded %d missing knowledge base documents to Supabase: %s", len(seeded), seeded)
        else:
            logger.info("All %d Supabase knowledge base documents already present; skipping seed.", len(SUPPORTED_DOC_KEYS))
        return seeded


def create_kb_storage(settings: Any) -> KnowledgeBaseStorage:
    """Builds the configured storage backend without falling back across modes on error."""
    mode = (getattr(settings, "knowledge_base_storage", "local") or "local").strip().lower()
    if mode == "local":
        return LocalKnowledgeBaseStorage(settings.knowledge_base_dir)
    if mode == "supabase":
        return SupabaseKnowledgeBaseStorage(
            supabase_url=getattr(settings, "supabase_url", ""),
            service_role_key=getattr(settings, "supabase_service_role_key", ""),
        )
    raise StorageError(
        f"Invalid KNOWLEDGE_BASE_STORAGE='{mode}'. Expected 'local' or 'supabase'."
    )
