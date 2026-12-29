"""``python -m sia`` — run the API, or prepare the database.

python -m sia                     start the server on :8000
python -m sia --migrate-only      apply migrations and seed, then exit
python -m sia --reset             delete the database file first (dev only)
"""

from __future__ import annotations

import argparse
import os

from sia.config import Settings, sqlite_path
from sia.db.migrate import apply_migrations
from sia.db.seed import seed
from sia.db.session import build_engine, build_session_factory


def main() -> None:
    parser = argparse.ArgumentParser(prog="sia", description="SIA learning loop server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--migrate-only", action="store_true")
    parser.add_argument(
        "--reset", action="store_true", help="delete the sqlite file first"
    )
    args = parser.parse_args()

    settings = Settings.from_env()

    if args.reset:
        path = sqlite_path(settings.database_url)
        if os.path.exists(path):
            os.remove(path)
        print(f"removed {path}")

    if not args.migrate_only:
        if settings.auth_mode == "local" and args.host not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            parser.error("Offline mode must bind to loopback")
        import uvicorn

        uvicorn.run(
            "sia.asgi:app",
            host=args.host,
            port=args.port,
            reload=False,
            proxy_headers=False,
            access_log=False,
        )
        return

    applied = apply_migrations(settings.database_url)
    print(f"migrations applied: {applied or 'none pending'}")

    factory = build_session_factory(build_engine(settings.database_url))
    with factory() as session:
        print(f"seed: {seed(session)}")


if __name__ == "__main__":
    main()
