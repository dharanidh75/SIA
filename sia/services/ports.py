"""Ports: the seams where a language model may be plugged in.

The adaptive loop never calls an LLM. Four jobs are model-shaped, and each sits
behind a port so the system runs, and is tested, without a key:

``TutorPort``    writes the explanation for a concept in a given teaching shape,
                 and the check question that goes with it.
``GraderPort``   reads a free-text answer and says how good it was.
``RoadmapPlannerPort`` drafts the first roadmap from a goal statement.
``DemoPort``     renders a runnable demo page for the AI-class tab.

Every adapter has a deterministic counterpart (``scripted``) that does the same
job from the concept record alone, and every model adapter falls back to it
rather than inventing an answer when the call fails.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Optional, Protocol, Sequence

from sia.models.entities import Concept, MasteryState, PracticeItem
from sia.models.value_objects import Outcome


@dataclass(frozen=True)
class Lesson:
    """An explanation of one concept, in one teaching shape."""

    concept_slug: str
    title: str
    body: str
    source: str  # "scripted" or "groq"
    approach: str = ""  # approach code, from the teaching catalog
    depth: int = 1


@dataclass(frozen=True)
class ExplanationStream:
    """Tokens as the tutor writes them, plus who wrote them.

    ``source`` is decided when the stream opens, not when it ends, so a client
    never has to guess whether it is reading the model or the fallback.
    """

    tokens: Iterator[str]
    source: str


@dataclass(frozen=True)
class CheckQuestion:
    """The question written to check whether the explanation landed."""

    prompt: str
    expected: str
    difficulty: int
    source: str = "scripted"


@dataclass(frozen=True)
class Grade:
    """What one answer was worth, and who decided."""

    score: float
    outcome: Outcome
    feedback: str
    graded_by: str = "scripted"


class TutorPort(Protocol):
    backend: str

    def stream_explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = "definition",
        depth: int = 1,
        learner_brief: str = "",
    ) -> ExplanationStream:  # pragma: no cover - protocol
        ...

    def check_question(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = "definition",
        depth: int = 1,
        explanation: str = "",
    ) -> CheckQuestion:  # pragma: no cover - protocol
        ...


class GraderPort(Protocol):
    backend: str

    def grade(
        self, *, concept: Concept, question: str, expected: str, answer: str
    ) -> Grade:  # pragma: no cover - protocol
        ...


@dataclass(frozen=True)
class MilestoneDraft:
    title: str
    description: str
    phase: str
    concept_slugs: list[str] = field(default_factory=list)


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
    card: Optional[dict[str, str]] = None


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

    def digest(
        self, *, concepts: Sequence[Concept]
    ) -> NewsDigest:  # pragma: no cover - protocol
        ...
