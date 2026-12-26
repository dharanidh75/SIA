"""Routing a learner's message to the right action.

v1 used a LangGraph graph whose orchestrator node asked the LLM to pick a tool
(researcher / tutor / developer). That works, but the routing decision is then
untestable without a model and changes between runs.

v2 keeps the graph as an optional adapter and makes the default route an
explicit rule set. LangGraph is not required to run SIA: if it is installed,
``build_graph`` compiles the same rules into a two-node graph; if not, the plain
router is used and ``graph_available()`` says so.
"""

from __future__ import annotations

from enum import Enum
from typing import Callable

from sia.models.value_objects import MasteryBand


class Intent(str, Enum):
    PRACTICE = "practice"
    EXPLAIN = "explain"
    PROGRESS = "progress"
    DEMO = "demo"


_PRACTICE_WORDS = ("next", "practise", "practice", "quiz", "question", "test me", "review")
_EXPLAIN_WORDS = ("explain", "what is", "what's", "how does", "teach", "why", "meaning")
_PROGRESS_WORDS = ("progress", "how am i", "score", "weak", "strong", "report")
_DEMO_WORDS = ("demo", "show me", "example", "visuali", "walk me through")


class TurnRouter:
    """Deterministic intent routing. First match wins, order matters."""

    def route(self, message: str) -> Intent:
        text = (message or "").strip().lower()
        if not text:
            return Intent.PRACTICE
        if any(word in text for word in _PRACTICE_WORDS):
            return Intent.PRACTICE
        if any(word in text for word in _PROGRESS_WORDS):
            return Intent.PROGRESS
        if any(word in text for word in _DEMO_WORDS):
            return Intent.DEMO
        if any(word in text for word in _EXPLAIN_WORDS) or text.endswith("?"):
            return Intent.EXPLAIN
        return Intent.PRACTICE


def graph_available() -> bool:
    try:  # pragma: no cover - depends on the environment
        import langgraph  # noqa: F401
    except Exception:
        return False
    return True


def build_graph(router: TurnRouter) -> Callable[[str], str] | None:
    """Compile the router into a LangGraph graph when the dependency exists.

    Returns None when langgraph is not installed, so callers fall back to
    ``router.route`` directly. Kept deliberately small: the value of the graph
    here is the seam, not the node count.
    """
    try:  # pragma: no cover - depends on the environment
        from langgraph.graph import END, StateGraph
    except Exception:
        return None

    def _route(state: dict) -> dict:  # pragma: no cover - exercised only with langgraph
        return {"intent": router.route(state.get("message", "")).value}

    graph = StateGraph(dict)  # pragma: no cover
    graph.add_node("route", _route)  # pragma: no cover
    graph.set_entry_point("route")  # pragma: no cover
    graph.add_edge("route", END)  # pragma: no cover
    compiled = graph.compile()  # pragma: no cover

    def run(message: str) -> str:  # pragma: no cover
        return compiled.invoke({"message": message})["intent"]

    return run
