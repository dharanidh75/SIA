"""Adapters for the model-shaped jobs.

``scripted`` needs nothing: it renders the concept record in the shape of the
chosen teaching approach, writes the check question for that approach, and
grades an answer by how much of the reference answer it actually covers. It is
what runs in tests and in any deployment without a key, and it is what a model
adapter falls back to rather than inventing an answer when a call fails.

``groq`` speaks Groq's OpenAI-compatible API with httpx. Explanations stream
token by token; the check question and the grade are single JSON calls.

Nothing in this module is vendor-specific above the adapter class. A different
provider means one more adapter and one more branch in the ``build_*``
functions, not a change anywhere else in the system.
"""

from __future__ import annotations

from sia.config import DEFAULT_GROQ_MODEL as DEFAULT_GROQ_MODEL
from sia.services.ports import (
    DemoPort,
    GraderPort,
    RoadmapPlannerPort,
    TutorPort,
)

from .curriculum import GroqRoadmapPlanner as GroqRoadmapPlanner
from .curriculum import ScriptedRoadmapPlanner as ScriptedRoadmapPlanner
from .demos import GroqDemoRenderer as GroqDemoRenderer
from .demos import ScriptedDemoRenderer as ScriptedDemoRenderer
from .grading import GroqGrader as GroqGrader
from .grading import ScriptedGrader as ScriptedGrader
from .model_tutor import GroqTutor as GroqTutor
from .provider_common import GROQ_URL as GROQ_URL
from .scripted_tutor import ScriptedTutor as ScriptedTutor

# -- builders ---------------------------------------------------------------


def build_tutor(backend: str, *, api_key: str = "", model: str = "") -> TutorPort:
    if backend == "groq" and api_key:
        return GroqTutor(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedTutor()


def build_grader(backend: str, *, api_key: str = "", model: str = "") -> GraderPort:
    if backend == "groq" and api_key:
        return GroqGrader(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedGrader()


def build_roadmap_planner(
    backend: str, *, api_key: str = "", model: str = ""
) -> RoadmapPlannerPort:
    if backend == "groq" and api_key:
        return GroqRoadmapPlanner(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedRoadmapPlanner()


def build_demo_renderer(
    backend: str, *, api_key: str = "", model: str = ""
) -> DemoPort:
    if backend == "groq" and api_key:
        return GroqDemoRenderer(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedDemoRenderer()
