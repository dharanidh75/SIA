"""Controllers: HTTP edges. Thin by design — they validate, call a service, and present."""

from sia.controllers.app import create_app

__all__ = ["create_app"]
