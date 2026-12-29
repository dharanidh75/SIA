"""Run immutable SQLite history before Alembic. PostgreSQL starts at Alembic."""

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


def _legacy(database_url: str, directory: Path | None = None) -> list[str]:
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
        done = {
            row[0]
            for row in connection.execute("SELECT version FROM schema_migrations")
        }

        for file in migration_files(directory):
            version = file.stem
            if version in done:
                continue
            script = file.read_text(encoding="utf-8")
            try:
                connection.executescript("BEGIN IMMEDIATE;\n" + script)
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


def apply_migrations(database_url: str, directory: Path | None = None) -> list[str]:
    from alembic import command
    from alembic.config import Config

    from sia.db.session import build_engine

    sqlite = database_url.startswith("sqlite:///")
    applied = _legacy(database_url, directory) if sqlite else []
    if directory is not None or database_url == "sqlite:///:memory:":
        return applied
    engine = build_engine(database_url)
    try:
        with engine.begin() as conn:
            if sqlite:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.exec_driver_sql("SELECT pg_advisory_xact_lock(732052)")
                conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS sia")
                conn.exec_driver_sql("REVOKE ALL ON SCHEMA sia FROM PUBLIC")
            cfg = Config()
            cfg.set_main_option(
                "script_location", str(Path(__file__).with_name("alembic"))
            )
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
    finally:
        engine.dispose()
    return applied
