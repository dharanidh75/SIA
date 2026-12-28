from __future__ import annotations

from typing import Optional

from sia.models.entities import (
    Concept,
    MasteryState,
)
from sia.models.value_objects import (
    band_for,
)
from sia.services.planner import PracticeDecision
from sia.services.teaching import approach_name

from .study_types import (
    ConceptProgress,
    SessionSnapshot,
)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text


def _concept_progress(
    concept: Concept, state: Optional[MasteryState]
) -> ConceptProgress:
    score = state.score if state else 0.0
    evidence = state.evidence_count if state else 0
    return ConceptProgress(
        concept=concept,
        score=score,
        band=band_for(score, evidence).value,
        evidence_count=evidence,
        last_attempt_at=state.last_attempt_at if state else None,
    )


def _item_payload(
    *,
    concept: Concept,
    item,
    mastery: Optional[MasteryState],
    reason: str,
    approach: str = "",
    depth: int = 0,
    rationale: str = "",
) -> Optional[dict]:
    if item is None:
        return None
    score = mastery.score if mastery else 0.0
    evidence = mastery.evidence_count if mastery else 0
    return {
        "id": item.id,
        "prompt": item.prompt,
        "difficulty": item.difficulty,
        "concept": concept.name,
        "concept_slug": concept.slug,
        "mastery": score,
        "reason": reason,
        "approach": approach,
        "approach_name": approach_name(approach) if approach else "",
        "depth": depth,
        "rationale": rationale,
        "explanation": (
            f"{concept.name} was chosen because it is "
            f"{_REASON_TEXT.get(reason, reason)} "
            f"(mastery {score:.2f}, {evidence} "
            f"{'attempt' if evidence == 1 else 'attempts'} so far)."
        ),
    }


def decision_payload(
    decision: Optional[PracticeDecision], explanation=None
) -> Optional[dict]:
    if decision is None or decision.item is None:
        return None
    return {
        "id": decision.item.id,
        "prompt": decision.item.prompt,
        "difficulty": decision.item.difficulty,
        "concept": decision.concept.name,
        "concept_slug": decision.concept.slug,
        "mastery": decision.mastery,
        "reason": decision.reason,
        "approach": explanation.approach_code if explanation else "",
        "approach_name": (
            approach_name(explanation.approach_code) if explanation else ""
        ),
        "depth": explanation.depth if explanation else 0,
        "rationale": explanation.rationale if explanation else "",
        "explanation": (
            f"{decision.concept.name} was chosen because it is "
            f"{_REASON_TEXT.get(decision.reason, decision.reason)} "
            f"(mastery {decision.mastery:.2f}, {decision.evidence_count} "
            f"{'attempt' if decision.evidence_count == 1 else 'attempts'} so far)."
        ),
    }


_REASON_TEXT = {
    "due_review": "a review that is due, lowest mastery first",
    "frontier": "the weakest concept whose prerequisites are met",
    "maintenance": "the weakest concept overall, because nothing is due",
    "lesson": "the concept you are on",
}


def _practice_line(payload: dict) -> str:
    return (
        f"Next up: {payload['concept']}.\n\n"
        f"{payload['prompt']}\n"
        f"(difficulty {payload['difficulty']} of 5)\n\n"
        f"Why this one: {payload['explanation']}"
    )


def _meta(snapshot: SessionSnapshot, practice_item: Optional[dict] = None) -> dict:
    item = practice_item if practice_item is not None else snapshot.practice_item
    return {
        "roadmap_status": snapshot.roadmap_status,
        "active_node_title": snapshot.active_node_title,
        "current_tech_stack": snapshot.current_tech_stack,
        "current_day": snapshot.current_day,
        "day_completed": snapshot.day_completed,
        "generated_code": False,
        "news_data": None,
        "practice_item": item,
    }
