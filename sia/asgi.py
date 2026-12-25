"""ASGI entry point: ``uvicorn sia.asgi:app``."""

from __future__ import annotations

from sia.controllers.app import create_app

app = create_app()
