from __future__ import annotations

from sqlalchemy.orm import Session


class Repository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def flush(self) -> None:
        self.session.flush()


def _created_at_of(entity: object):
    """Practice items and roadmaps carry no created_at attribute; stamp at write."""
    from sia.models.value_objects import utcnow

    return getattr(entity, "created_at", None) or utcnow()
