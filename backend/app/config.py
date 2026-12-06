import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent


DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]


def _parse_cors_origins(raw: str) -> list[str]:
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    cors_origins: list[str]
    knowledge_base_dir: Path
    env_file_exists: bool
    knowledge_base_storage: str = "local"
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    @property
    def gemini_configured(self) -> bool:
        key = self.gemini_api_key.strip()
        if not key or key.lower() in {"your_gemini_api_key_here", "changeme"}:
            return False
        return True

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url.strip() and self.supabase_service_role_key.strip())


def get_settings() -> Settings:
    env_path = BACKEND_DIR / ".env"
    load_dotenv(env_path, override=False)
    kb_dir_raw = os.getenv("KNOWLEDGE_BASE_DIR", "").strip()
    kb_dir = (
        Path(kb_dir_raw).expanduser().resolve()
        if kb_dir_raw
        else BACKEND_DIR / "knowledge_base"
    )
    storage_mode = (os.getenv("KNOWLEDGE_BASE_STORAGE", "local").strip().lower() or "local")
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        cors_origins=_parse_cors_origins(
            os.getenv("CORS_ORIGINS", ",".join(DEFAULT_CORS_ORIGINS))
        ),
        knowledge_base_dir=kb_dir,
        env_file_exists=env_path.exists(),
        knowledge_base_storage=storage_mode,
        supabase_url=os.getenv("SUPABASE_URL", "").strip(),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
    )
