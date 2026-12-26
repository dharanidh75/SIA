"""Ports: the seams where a language model may be plugged in.

The adaptive loop never calls an LLM. Two things do: explaining a concept to the
learner, and drafting the first version of a roadmap from a goal statement. Both
sit behind a port so the system can run, and be tested, without a key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol, Sequence

from sia.models.entities import Concept, MasteryState, PracticeItem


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


@dataclass(frozen=True)
class Demo:
    """A runnable demo of one concept, rendered for the AI-class tab."""

    title: str
    description: str
    component_type: str  # "html"
    code: str
    source: str  # "scripted" or "groq"


@dataclass(frozen=True)
class NewsArticle:
    tag: str
    title: str
    summary: str
    source: str
    url: str = ""


@dataclass(frozen=True)
class NewsDigest:
    """Headlines for the concepts the learner is on. May be empty, never invented."""

    headline: Optional[str]
    articles: list[NewsArticle] = field(default_factory=list)
    source: str = "none"
    message: str = ""


class DemoPort(Protocol):
    backend: str

    def render(
        self, *, concept: Concept, item: Optional["PracticeItem"] = None
    ) -> Demo:  # pragma: no cover - protocol
        ...


class NewsPort(Protocol):
    backend: str

    def digest(self, *, concepts: Sequence[Concept]) -> NewsDigest:  # pragma: no cover - protocol
        ...
