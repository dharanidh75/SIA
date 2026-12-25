"""Schema rules, asserted rather than assumed.

These are the checks v1 would have failed: no primary keys missing, foreign keys
enforced, cascades that actually cascade, and no column holding a list.
"""

from __future__ import annotations

import re
import sqlite3

import pytest
from sqlalchemy import text

from sia.config import sqlite_path
from sia.db.migrate import apply_migrations
from sia.db.session import build_engine
from sia.models.orm import Base

MULTI_VALUE_PATTERN = re.compile(r"(tags?|list|csv|comma|semicolon)$", re.IGNORECASE)


@pytest.fixture
def database(tmp_path) -> str:
    url = f"sqlite:///{tmp_path / 'schema.db'}"
    apply_migrations(url)
    return url


@pytest.fixture
def connection(database):
    connection = sqlite3.connect(sqlite_path(database))
    yield connection
    connection.close()


def tables(connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return sorted(row[0] for row in rows)


def test_every_table_has_a_primary_key(connection):
    for table in tables(connection):
        columns = connection.execute(f"PRAGMA table_info({table})").fetchall()
        assert any(column[5] for column in columns), f"{table} has no primary key"


def test_no_column_stores_multiple_values(connection):
    offenders = []
    for table in tables(connection):
        for column in connection.execute(f"PRAGMA table_info({table})").fetchall():
            name = column[1]
            if MULTI_VALUE_PATTERN.search(name):
                offenders.append(f"{table}.{name}")
    assert offenders == [], f"multi-valued columns break 1NF: {offenders}"


def test_every_foreign_key_is_indexed(connection):
    missing = []
    for table in tables(connection):
        fks = connection.execute(f"PRAGMA foreign_key_list({table})").fetchall()
        for fk in fks:
            column = fk[3]
            indexed = False
            for index in connection.execute(f"PRAGMA index_list({table})").fetchall():
                index_name = index[1]
                indexed_columns = [
                    row[2] for row in connection.execute(f"PRAGMA index_info({index_name})")
                ]
                if indexed_columns and indexed_columns[0] == column:
                    indexed = True
                    break
            if not indexed:
                missing.append(f"{table}.{column}")
    assert missing == [], f"unindexed foreign keys: {missing}"


def test_foreign_keys_are_enforced_on_every_connection(database):
    engine = build_engine(database)
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_a_dangling_foreign_key_is_rejected(connection):
    connection.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO goals (id, learner_id, statement, status, created_at) "
            "VALUES ('g1', 'no-such-learner', 'x', 'draft', '2026-12-26 09:00:00')"
        )


def test_cascade_delete_really_cascades(connection):
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        "INSERT INTO learners (id, handle, created_at) VALUES ('L1', 'x', '2026-12-26 09:00:00')"
    )
    connection.execute(
        "INSERT INTO study_sessions (id, learner_id, started_at) "
        "VALUES ('S1', 'L1', '2026-12-26 09:00:00')"
    )
    connection.execute(
        "INSERT INTO turns (id, session_id, role, content, created_at) "
        "VALUES ('T1', 'S1', 'learner', 'hello', '2026-12-26 09:00:01')"
    )
    connection.execute("DELETE FROM learners WHERE id = 'L1'")
    connection.commit()

    assert connection.execute("SELECT count(*) FROM study_sessions").fetchone()[0] == 0
    assert connection.execute("SELECT count(*) FROM turns").fetchone()[0] == 0


def test_check_constraints_reject_bad_enums(connection):
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        "INSERT INTO learners (id, handle, created_at) VALUES ('L1', 'x', '2026-12-26 09:00:00')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO goals (id, learner_id, statement, status, created_at) "
            "VALUES ('g1', 'L1', 'x', 'not-a-status', '2026-12-26 09:00:00')"
        )


def test_migrations_are_idempotent(database):
    assert apply_migrations(database) == []  # already applied


def test_orm_mapping_matches_the_migration(connection):
    """The ORM and the DDL must describe the same tables and columns."""
    mapped = {
        table.name: {column.name for column in table.columns} for table in Base.metadata.tables.values()
    }
    actual = {
        table: {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for table in tables(connection)
    }
    assert set(mapped) == set(actual)
    for table, columns in mapped.items():
        assert columns == actual[table], f"column drift in {table}"


def test_attempts_do_not_duplicate_the_concept(connection):
    """Attempt -> practice item -> concept. Storing concept_id here would be a 3NF break."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(attempts)")}
    assert "concept_id" not in columns
