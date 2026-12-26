"""Starter curriculum: what can be learned, not what will be asked.

Nine concepts with their prerequisite edges, and the taxonomy of teaching
approaches the policy chooses over. There is deliberately no question bank: the
tutor writes every question, for one learner at one moment, from the concept
record and that learner's state. Seeding questions here would put the content
back in the database and take it away from the model.

Concept ids are derived from the slug with uuid5, so seeding twice produces the
same ids.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from sia.models.entities import Concept, TeachingApproach
from sia.models.repositories import ConceptRepository, TeachingApproachRepository
from sia.services.teaching import APPROACH_CATALOG

NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


def concept_id(slug: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"concept:{slug}"))


def approach_id(code: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"approach:{code}"))


@dataclass(frozen=True)
class SeedConcept:
    slug: str
    name: str
    description: str
    prerequisites: tuple[str, ...] = ()


CURRICULUM: tuple[SeedConcept, ...] = (
    SeedConcept(
        slug="python-core",
        name="Python core",
        description="Foundational: variables, types, control flow, functions and scope.",
    ),
    SeedConcept(
        slug="data-structures",
        name="Data structures",
        description="Foundational: lists, dictionaries, sets, and the cost of each operation.",
        prerequisites=("python-core",),
    ),
    SeedConcept(
        slug="sql-relational",
        name="Relational SQL",
        description="Foundational: tables, keys, joins and SELECT.",
    ),
    SeedConcept(
        slug="normalization",
        name="Database normalisation",
        description="Intermediate: first to third normal form, and why duplication hurts.",
        prerequisites=("sql-relational",),
    ),
    SeedConcept(
        slug="http-fundamentals",
        name="HTTP fundamentals",
        description="Foundational: methods, status codes, headers and statelessness.",
    ),
    SeedConcept(
        slug="async-io",
        name="Async I/O",
        description="Intermediate: the event loop, coroutines, and what blocks them.",
        prerequisites=("python-core",),
    ),
    SeedConcept(
        slug="fastapi",
        name="FastAPI",
        description="Intermediate: routing, request validation and dependency injection.",
        prerequisites=("http-fundamentals", "python-core"),
    ),
    SeedConcept(
        slug="testing",
        name="Testing",
        description="Intermediate: unit versus integration, fixtures and assertions.",
        prerequisites=("python-core",),
    ),
    SeedConcept(
        slug="system-design-basics",
        name="System design basics",
        description="Advanced: trade-offs, caching and scaling reads.",
        prerequisites=("sql-relational", "http-fundamentals"),
    ),
)


def seed(session: Session) -> dict[str, int]:
    """Insert the curriculum and the approach taxonomy. Idempotent by slug and code."""
    concepts = ConceptRepository(session)
    approaches = TeachingApproachRepository(session)
    created_concepts = 0
    created_approaches = 0

    for seed_concept in CURRICULUM:
        concept = concepts.get_by_slug(seed_concept.slug)
        if concept is None:
            concepts.add(
                Concept(
                    id=concept_id(seed_concept.slug),
                    slug=seed_concept.slug,
                    name=seed_concept.name,
                    description=seed_concept.description,
                )
            )
            created_concepts += 1

    for spec in APPROACH_CATALOG:
        if approaches.get_by_code(spec.code) is None:
            approaches.add(
                TeachingApproach(
                    id=approach_id(spec.code),
                    code=spec.code,
                    name=spec.name,
                    description=spec.instruction,
                )
            )
            created_approaches += 1

    known = concepts.prerequisites()
    for seed_concept in CURRICULUM:
        concept = concepts.get_by_slug(seed_concept.slug)
        if concept is None:
            continue
        current = known.get(concept.id, set())
        for prerequisite_slug in seed_concept.prerequisites:
            prerequisite = concepts.get_by_slug(prerequisite_slug)
            if prerequisite and prerequisite.id not in current:
                concepts.add_prerequisite(concept.id, prerequisite.id)

    session.commit()
    return {"concepts": created_concepts, "approaches": created_approaches}
