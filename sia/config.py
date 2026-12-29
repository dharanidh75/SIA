"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = PACKAGE_DIR / "db" / "migrations"

# Domain constants that a deployment may want to tune. They are here rather than
# in the services so that every threshold the system uses is visible in one file.
DEFAULT_PREREQUISITE_THRESHOLD = 0.60
DEFAULT_MASTERY_THRESHOLD = 0.80


DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default="sqlite:///./sia.db", repr=False)
    tutor_backend: str = "scripted"  # "scripted" | "groq"
    grader_backend: str = "scripted"  # "scripted" | "groq" (reports as "model")
    groq_api_key: str = field(default="", repr=False)
    # Groq retires models; this is the default, not a promise. The adapter
    # falls back to the scripted tutor when the model is gone, and the lesson's
    # `source` field says which one answered. GROQ_MODEL overrides it.
    groq_model: str = DEFAULT_GROQ_MODEL
    prerequisite_threshold: float = DEFAULT_PREREQUISITE_THRESHOLD
    mastery_threshold: float = DEFAULT_MASTERY_THRESHOLD
    # The news tab is the only part of the app that needs the network. A
    # Settings built in code (tests, the demo script) is offline by default;
    # from_env turns it on, because that is the deployment path.
    news_backend: str = "none"  # "hacker-news" | "none"
    news_timeout: float = 5.0
    ui_dir: str = ""  # built React app to serve, if present

    auto_migrate: bool = True
    auth_mode: str = "local"
    supabase_url: str = ""
    publishable_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.getenv("GROQ_API_KEY", "").strip()
        # An explicit override wins; otherwise the backend follows the key's
        # presence, so the app never claims to be LLM-backed when it is not.
        backend = os.getenv("SIA_TUTOR_BACKEND", "").strip() or (
            "groq" if key else "scripted"
        )
        grader = os.getenv("SIA_GRADER_BACKEND", "").strip() or (
            "groq" if key else "scripted"
        )
        return cls(
            auto_migrate=os.getenv("DATABASE_URL", "sqlite:///").startswith(
                "sqlite:///"
            ),
            auth_mode=os.getenv("SIA_AUTH_MODE", "supabase"),
            supabase_url=os.getenv("SUPABASE_URL", "").rstrip("/"),
            publishable_key=os.getenv("SUPABASE_PUBLISHABLE_KEY", ""),
            database_url=os.getenv("DATABASE_URL", "sqlite:///./sia.db"),
            tutor_backend=backend,
            grader_backend=grader,
            groq_api_key=key,
            groq_model=os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL),
            prerequisite_threshold=float(
                os.getenv("SIA_PREREQUISITE_THRESHOLD", DEFAULT_PREREQUISITE_THRESHOLD)
            ),
            mastery_threshold=float(
                os.getenv("SIA_MASTERY_THRESHOLD", DEFAULT_MASTERY_THRESHOLD)
            ),
            news_backend=os.getenv("SIA_NEWS_BACKEND", "hacker-news").strip() or "none",
            news_timeout=float(os.getenv("SIA_NEWS_TIMEOUT", "5.0")),
            ui_dir=os.getenv("SIA_UI_DIR", "").strip(),
        )


def sqlite_path(database_url: str) -> str:
    """Return the filesystem path for a sqlite URL, or raise for other backends."""
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError(
            "This build migrates SQLite databases only. Use sqlite:///path/to/file.db."
        )
    return database_url[len(prefix) :]
