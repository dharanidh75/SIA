"""Engine and session plumbing.

The engine turns SQLite foreign keys on for every connection. Without this
pragma SQLite silently ignores every REFERENCES clause, which is how v1's
"on delete cascade" ended up decorative.
"""

from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from sia.config import sqlite_path


def build_engine(database_url: str) -> Engine:
    is_sqlite = database_url.startswith("sqlite:///")
    if not is_sqlite:
        from sqlalchemy.engine import make_url

        url = make_url(database_url)
        if url.get_backend_name() != "postgresql":
            raise ValueError("Expected PostgreSQL or SQLite")
        return create_engine(
            url.set(drivername="postgresql+psycopg"),
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={
                "options": "-csearch_path=sia -clock_timeout=5000 -cstatement_timeout=30000",
                "connect_timeout": 8,
                "prepare_threshold": None,
            },
        )
    engine = create_engine(
        database_url,
        future=True,
        hide_parameters=True,
        connect_args={"check_same_thread": False} if is_sqlite else {},
    )
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _enforce_foreign_keys(
            dbapi_connection, _record
        ):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)


def ensure_parent_dir(database_url: str) -> None:
    """Create the directory for a file-backed sqlite database."""
    import os

    if not database_url.startswith("sqlite:///"):
        return
    path = sqlite_path(database_url)
    if path and path != ":memory:":
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
