"""Offline, one-way import of an upgraded SQLite snapshot into empty PostgreSQL."""

import os

from sqlalchemy import select

from sia.config import sqlite_path
from sia.db.migrate import apply_migrations
from sia.db.session import build_engine
from sia.models.orm import Base


def transfer(source: str, target: str):
    if not os.path.isfile(sqlite_path(source)) or not target.startswith(
        ("postgresql://", "postgresql+psycopg://")
    ):
        raise ValueError("Expected existing SQLite snapshot and PostgreSQL target")
    apply_migrations(target)
    old, new = build_engine(source), build_engine(target)
    try:
        with old.connect() as reader, new.begin() as writer:
            reader.exec_driver_sql("BEGIN")
            if (
                reader.exec_driver_sql(
                    "SELECT version_num FROM sia_version"
                ).scalar_one()
                != "m2_accounts"
            ):
                raise ValueError("Upgrade the source snapshot first")
            if reader.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise ValueError("Source has broken references")
            writer.exec_driver_sql("SELECT pg_advisory_xact_lock(732052)")
            for table in Base.metadata.sorted_tables:
                if table.name == "sia_version":
                    continue
                if writer.execute(select(table).limit(1)).first():
                    raise ValueError("Target must be empty")
                for rows in reader.execute(select(table)).mappings().partitions(500):
                    writer.execute(table.insert(), [dict(row) for row in rows])
    finally:
        old.dispose()
        new.dispose()


if __name__ == "__main__":
    transfer(os.environ["SIA_SNAPSHOT_URL"], os.environ["DATABASE_URL"])
