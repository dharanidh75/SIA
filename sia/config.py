"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = PACKAGE_DIR / "db" / "migrations"

# Domain constants that a deployment may want to tune. They are here rather than
# in the services so that every threshold the system uses is visible in one file.
DEFAULT_PREREQUISITE_THRESHOLD = 0.60
DEFAULT_MASTERY_THRESHOLD = 0.80


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./sia.db"
    tutor_backend: str = "scripted"      # "scripted" | "groq"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    prerequisite_threshold: float = DEFAULT_PREREQUISITE_THRESHOLD
    mastery_threshold: float = DEFAULT_MASTERY_THRESHOLD

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.getenv("GROQ_API_KEY", "").strip()
        # An explicit override wins; otherwise the backend follows the key's
        # presence, so the app never claims to be LLM-backed when it is not.
        backend = os.getenv("SIA_TUTOR_BACKEND", "").strip() or ("groq" if key else "scripted")
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./sia.db"),
            tutor_backend=backend,
            groq_api_key=key,
            groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            prerequisite_threshold=float(
                os.getenv("SIA_PREREQUISITE_THRESHOLD", DEFAULT_PREREQUISITE_THRESHOLD)
            ),
            mastery_threshold=float(
                os.getenv("SIA_MASTERY_THRESHOLD", DEFAULT_MASTERY_THRESHOLD)
            ),
        )


def sqlite_path(database_url: str) -> str:
    """Return the filesystem path for a sqlite URL, or raise for other backends."""
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError(
            "This build migrates SQLite databases only. "
            f"Got DATABASE_URL={database_url!r}. Use sqlite:///path/to/file.db."
        )
    return database_url[len(prefix):]
