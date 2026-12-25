"""Intent routing stays deterministic without a model."""

from __future__ import annotations

import pytest

from sia.services.orchestrator import Intent, TurnRouter, graph_available


@pytest.fixture
def router() -> TurnRouter:
    return TurnRouter()


@pytest.mark.parametrize(
    "message,expected",
    [
        ("what's next", Intent.PRACTICE),
        ("quiz me on joins", Intent.PRACTICE),
        ("explain foreign keys", Intent.EXPLAIN),
        ("why does a LEFT JOIN keep nulls?", Intent.EXPLAIN),
        ("how am I doing", Intent.PROGRESS),
        ("show my progress", Intent.PROGRESS),
        ("", Intent.PRACTICE),
    ],
)
def test_routing(router, message, expected):
    assert router.route(message) is expected


def test_langgraph_is_optional():
    """The build must work whether or not langgraph is installed."""
    assert isinstance(graph_available(), bool)
