"""Bootstrap an empty private PostgreSQL schema and extend legacy SQLite."""

import re

from alembic import op

from sia.config import MIGRATIONS_DIR

revision = "m2_accounts"
down_revision = None


def _postgres():
    # Port immutable SQLite DDL. Create the final attempts table directly.
    first, second = [
        (MIGRATIONS_DIR / name).read_text(encoding="utf8")
        for name in ("001_init.sql", "002_teaching_policy.sql")
    ]
    sql = re.sub(
        r"CREATE TABLE attempts .*?(?=CREATE TABLE mastery_states)",
        "",
        first,
        flags=re.S,
    )
    sql += second.split("INSERT INTO attempts_new")[0].replace(
        "attempts_new", "attempts"
    )
    sql += second.split("ALTER TABLE attempts_new RENAME TO attempts;")[1]
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"(\w+_at)\s+TEXT", r"\1 TIMESTAMP", sql)
    op.execute(
        "CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMP NOT NULL)"
    )
    for statement in sql.replace(" REAL ", " DOUBLE PRECISION ").split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        _postgres()
    op.execute("""CREATE TABLE accounts (
        subject TEXT PRIMARY KEY NOT NULL CHECK(length(subject)=36),
        learner_id TEXT UNIQUE NOT NULL REFERENCES learners(id) ON DELETE RESTRICT,
        linked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    op.execute("""CREATE TABLE answer_receipts (
        learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
        request_key TEXT NOT NULL CHECK(length(request_key) BETWEEN 1 AND 96),
        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
        result TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(learner_id, request_key))""")
