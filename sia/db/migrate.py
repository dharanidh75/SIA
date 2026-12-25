"""A very small forward-only migration runner.

Every ``*.sql`` file in ``sia/db/migrations`` is applied once, in filename
order, inside a transaction, and recorded in ``schema_migrations``. Re-running
is a no-op. This is enough for a single-file SQLite deployment and is honest
about it: there are no down-migrations.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sia.config import MIGRATIONS_DIR, sqlite_path


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def migration_files(directory: Path | None = None) -> list[Path]:
    directory = directory or MIGRATIONS_DIR
    return sorted(path for path in directory.glob("*.sql"))


def apply_migrations(database_url: str, directory: Path | None = None) -> list[str]:
    """Apply pending migrations and return the versions applied this run."""
    path = sqlite_path(database_url)
    applied: list[str] = []

    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        done = {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}

        for file in migration_files(directory):
            version = file.stem
            if version in done:
                continue
            script = file.read_text(encoding="utf-8")
            try:
                connection.executescript(script)
                connection.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, _now()),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            applied.append(version)
    finally:
        connection.close()

    return applied
