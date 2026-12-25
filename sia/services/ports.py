"""Ports: the seams where a language model may be plugged in.

The adaptive loop never calls an LLM. Two things do: explaining a concept to the
learner, and drafting the first version of a roadmap from a goal statement. Both
sit behind a port so the system can run, and be tested, without a key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol, Sequence

from sia.models.entities import Concept, MasteryState


@dataclass(frozen=True)
class Lesson:
    concept_slug: str
    title: str
    body: str
    source: str  # "scripted" or "groq"


@dataclass(frozen=True)
class MilestoneDraft:
    title: str
    description: str
    phase: str
    concept_slugs: list[str] = field(default_factory=list)


class TutorPort(Protocol):
    backend: str

    def explain(
        self, *, concept: Concept, mastery: Optional[MasteryState] = None
    ) -> Lesson:  # pragma: no cover - protocol
        ...


class RoadmapPlannerPort(Protocol):
    backend: str

    def draft(
        self, *, statement: str, catalog: Sequence[Concept]
    ) -> list[MilestoneDraft]:  # pragma: no cover - protocol
        ...
