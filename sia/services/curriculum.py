from __future__ import annotations

from typing import Sequence

from sia.models.entities import Concept
from sia.services.ports import (
    MilestoneDraft,
)
from sia.services.teaching import phase_of

from .prompts import (
    planning_prompt,
)
from .provider_common import PROVIDER_ERRORS, GroqAdapter
from .provider_outputs import PlanOutput

# -- roadmap drafting -------------------------------------------------------


class ScriptedRoadmapPlanner:
    """Draft a roadmap by matching goal keywords against the concept catalog."""

    backend = "scripted"

    def draft(
        self, *, statement: str, catalog: Sequence[Concept]
    ) -> list[MilestoneDraft]:
        words = {word.strip(".,:;()").lower() for word in statement.split()}
        matched = [
            concept
            for concept in catalog
            if concept.slug in words
            or any(part in words for part in concept.name.lower().split())
        ]
        # A goal that matches fewer than three concepts is not specific enough to
        # plan against, so the whole catalog is used rather than a one-line plan.
        chosen = matched if len(matched) >= 3 else list(catalog)
        chosen = sorted(chosen, key=lambda c: c.slug)

        by_phase: dict[str, list[str]] = {
            "foundational": [],
            "intermediate": [],
            "advanced": [],
        }
        for concept in chosen:
            by_phase[phase_of(concept)].append(concept.slug)

        drafts: list[MilestoneDraft] = []
        for phase, slugs in by_phase.items():
            if not slugs:
                continue
            drafts.append(
                MilestoneDraft(
                    title=f"{phase.capitalize()} ground",
                    description=f"{len(slugs)} concepts at the {phase} level, in prerequisite order.",
                    phase=phase,
                    concept_slugs=slugs,
                )
            )
        return drafts


class GroqRoadmapPlanner(GroqAdapter):
    backend = "groq"

    def draft(
        self, *, statement: str, catalog: Sequence[Concept]
    ) -> list[MilestoneDraft]:
        slugs = [concept.slug for concept in catalog]
        prompt = planning_prompt(slugs, statement)
        try:
            output = self.structured(prompt, PlanOutput, 0.2)
            available = set(slugs)
            used = set()
            drafts = []
            for item in output.milestones:
                for slug in item.concepts:
                    if slug not in available or slug in used:
                        raise ValueError("Unknown or repeated concept")
                    used.add(slug)
                drafts.append(
                    MilestoneDraft(
                        title=item.title,
                        description=item.description,
                        phase=item.phase,
                        concept_slugs=item.concepts,
                    )
                )
            return drafts
        except PROVIDER_ERRORS:
            self.fallback()
        return ScriptedRoadmapPlanner().draft(statement=statement, catalog=catalog)
