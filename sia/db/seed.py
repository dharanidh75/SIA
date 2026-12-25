"""Starter curriculum.

Nine concepts, twenty-six practice items and prerequisite edges, so the adaptive
loop can be exercised with no LLM and no network. Concept ids are derived from
the slug with uuid5, so seeding twice produces the same ids.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from sia.models.entities import Concept, PracticeItem
from sia.models.repositories import ConceptRepository, PracticeItemRepository

NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


def concept_id(slug: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"concept:{slug}"))


def item_id(slug: str, prompt: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"item:{slug}:{prompt}"))


@dataclass(frozen=True)
class SeedConcept:
    slug: str
    name: str
    description: str
    prerequisites: tuple[str, ...] = ()
    items: tuple[tuple[str, str, int], ...] = ()


CURRICULUM: tuple[SeedConcept, ...] = (
    SeedConcept(
        slug="python-core",
        name="Python core",
        description="Foundational: variables, types, control flow, functions and scope.",
        items=(
            ("What is the difference between a list and a tuple in Python?",
             "Lists are mutable, tuples are immutable", 1),
            ("What does a function's local scope contain?",
             "Names bound inside the function, plus its arguments", 2),
            ("Why does a mutable default argument surprise people?",
             "It is created once at definition time and shared across calls", 3),
        ),
    ),
    SeedConcept(
        slug="data-structures",
        name="Data structures",
        description="Foundational: lists, dictionaries, sets, and the cost of each operation.",
        prerequisites=("python-core",),
        items=(
            ("What is the average time to look up a key in a dict?",
             "O(1) average", 1),
            ("When is a set the right choice over a list?",
             "When membership or uniqueness matters, not order", 2),
            ("What is the worst case for a dict lookup and why?",
             "O(n) when every key collides into the same bucket", 3),
        ),
    ),
    SeedConcept(
        slug="sql-relational",
        name="Relational SQL",
        description="Foundational: tables, keys, joins and SELECT.",
        items=(
            ("What does a foreign key guarantee?",
             "That the referencing value exists in the referenced table", 1),
            ("What is the difference between INNER JOIN and LEFT JOIN?",
             "LEFT keeps unmatched rows from the left table, with NULLs", 2),
            ("What does GROUP BY do before an aggregate runs?",
             "Partitions rows into groups that share the grouped columns", 2),
        ),
    ),
    SeedConcept(
        slug="normalization",
        name="Database normalisation",
        description="Intermediate: first to third normal form, and why duplication hurts.",
        prerequisites=("sql-relational",),
        items=(
            ("What does first normal form forbid?",
             "Multi-valued columns: every cell holds one value", 1),
            ("Give a transitive dependency that breaks third normal form.",
             "Storing customer_city in a row that already stores customer_id", 3),
            ("Why move a repeating group into its own table?",
             "To remove update anomalies and duplicated facts", 2),
        ),
    ),
    SeedConcept(
        slug="http-fundamentals",
        name="HTTP fundamentals",
        description="Foundational: methods, status codes, headers and statelessness.",
        items=(
            ("Which status code means the request was understood but the input was invalid?",
             "400, or 422 for a validation failure", 1),
            ("Why is HTTP called stateless?",
             "Each request carries all the context the server needs", 2),
            ("What is the difference between 401 and 403?",
             "401 is unauthenticated, 403 is authenticated but not allowed", 2),
        ),
    ),
    SeedConcept(
        slug="async-io",
        name="Async I/O",
        description="Intermediate: the event loop, coroutines, and what blocks them.",
        prerequisites=("python-core",),
        items=(
            ("What blocks an asyncio event loop?",
             "A synchronous call that never yields, such as time.sleep", 2),
            ("What does await do?",
             "Suspends the coroutine so the loop can run other work", 1),
            ("When is async not faster than threads?",
             "For CPU-bound work: the GIL means no parallelism gain", 4),
        ),
    ),
    SeedConcept(
        slug="fastapi",
        name="FastAPI",
        description="Intermediate: routing, request validation and dependency injection.",
        prerequisites=("http-fundamentals", "python-core"),
        items=(
            ("What does a Pydantic model do at the request boundary?",
             "Validates and coerces the incoming payload", 1),
            ("How does dependency injection help testability?",
             "Dependencies can be swapped for fakes at the boundary", 2),
            ("What does a response_model add?",
             "Serialisation and filtering of the outgoing payload", 2),
        ),
    ),
    SeedConcept(
        slug="testing",
        name="Testing",
        description="Intermediate: unit versus integration, fixtures and assertions.",
        prerequisites=("python-core",),
        items=(
            ("What makes a test a unit test?",
             "It exercises one unit in isolation from I/O", 1),
            ("Why is a test that asserts nothing worse than no test?",
             "It reports success without checking behaviour", 2),
            ("What is the point of a fixture in pytest?",
             "Shared, explicit setup that is torn down after the test", 2),
        ),
    ),
    SeedConcept(
        slug="system-design-basics",
        name="System design basics",
        description="Advanced: trade-offs, caching and scaling reads.",
        prerequisites=("sql-relational", "http-fundamentals"),
        items=(
            ("What does a read-through cache buy you?",
             "Lower read latency, at the cost of staleness", 3),
            ("When does adding a read replica make a system worse?",
             "When reads must be strictly consistent", 4),
        ),
    ),
)


def seed(session: Session) -> dict[str, int]:
    """Insert the starter curriculum. Idempotent: existing slugs and prompts are skipped."""
    concepts = ConceptRepository(session)
    items = PracticeItemRepository(session)
    created_concepts = 0
    created_items = 0

    for seed_concept in CURRICULUM:
        concept = concepts.get_by_slug(seed_concept.slug)
        if concept is None:
            concept = concepts.add(
                Concept(
                    id=concept_id(seed_concept.slug),
                    slug=seed_concept.slug,
                    name=seed_concept.name,
                    description=seed_concept.description,
                )
            )
            created_concepts += 1

        existing_prompts = {item.prompt for item in items.items_for_concept(concept.id)}
        for prompt, answer, difficulty in seed_concept.items:
            if prompt in existing_prompts:
                continue
            items.add(
                PracticeItem(
                    id=item_id(seed_concept.slug, prompt),
                    concept_id=concept.id,
                    prompt=prompt,
                    answer=answer,
                    difficulty=difficulty,
                )
            )
            created_items += 1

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
    return {"concepts": created_concepts, "practice_items": created_items}
