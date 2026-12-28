from __future__ import annotations

import re

from sia.models.entities import Concept
from sia.models.value_objects import (
    Outcome,
    outcome_for_grade,
)
from sia.services.ports import (
    Grade,
)

from .prompts import (
    grading_prompt,
)
from .provider_common import PROVIDER_ERRORS, GroqAdapter
from .provider_outputs import GradeOutput

# -- grading ----------------------------------------------------------------

_STOPWORDS = {
    "the",
    "and",
    "for",
    "that",
    "this",
    "with",
    "from",
    "are",
    "was",
    "were",
    "you",
    "your",
    "its",
    "into",
    "than",
    "then",
    "when",
    "what",
    "which",
    "have",
    "has",
    "had",
    "not",
    "but",
    "can",
    "will",
    "would",
    "should",
    "about",
    "there",
    "their",
    "they",
    "them",
    "some",
    "any",
    "all",
    "one",
    "two",
    "how",
    "why",
    "does",
    "did",
    "doing",
    "use",
    "used",
    "using",
}


def _content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9_]+", (text or "").lower())
    return {word for word in words if len(word) > 2 and word not in _STOPWORDS}


def _stem(word: str) -> str:
    """A crude stem: the first five letters. mutable/mutability meet here."""
    return word[:5] if len(word) >= 5 else word


class ScriptedGrader:
    """Grades by how much of the reference answer the answer actually covers.

    Lexical, not semantic: it rewards the ideas in the reference answer being
    present and says which ones are missing. A word counts as covered when its
    first five letters match, so "stateless" covers "statelessness". It cannot
    tell a right answer phrased in unexpected words from a wrong one, which is
    exactly the gap a model adapter closes.
    """

    backend = "scripted"

    def grade(
        self, *, concept: Concept, question: str, expected: str, answer: str
    ) -> Grade:
        answer_tokens = _content_tokens(answer)
        expected_tokens = _content_tokens(expected) or _content_tokens(concept.name)
        if not answer_tokens:
            return Grade(
                score=0.0,
                outcome=Outcome.INCORRECT,
                feedback=(
                    "Nothing to grade: the answer was empty. Say what you think "
                    "in your own words, even if you are unsure."
                ),
                graded_by=self.backend,
            )

        answer_stems = {_stem(word) for word in answer_tokens}
        covered = {word for word in expected_tokens if _stem(word) in answer_stems}
        missing = expected_tokens - covered
        ratio = len(covered) / max(1, len(expected_tokens))
        # A little credit for a substantive answer that paraphrases the
        # reference instead of reusing its words.
        score = min(1.0, round(ratio * 1.15, 3))
        if len(_content_tokens(answer)) < 3:
            score = min(score, 0.2)

        covered_text = (
            "Covered: " + ", ".join(sorted(covered)) + "."
            if covered
            else "None of the reference ideas came through."
        )
        missing_text = (
            " Still missing: " + ", ".join(sorted(missing)) + "." if missing else ""
        )
        return Grade(
            score=score,
            outcome=outcome_for_grade(score),
            feedback=covered_text + missing_text,
            graded_by=self.backend,
        )


class GroqGrader(GroqAdapter):
    """Asks the model how good the answer is, and why."""

    backend = "model"

    def grade(
        self, *, concept: Concept, question: str, expected: str, answer: str
    ) -> Grade:
        prompt = grading_prompt(concept, question, expected, answer)
        try:
            output = self.structured(prompt, GradeOutput, 0.0)
            score = round(output.score, 3)
            return Grade(
                score=score,
                outcome=outcome_for_grade(score),
                feedback=output.feedback,
                graded_by=self.backend,
            )
        except PROVIDER_ERRORS:
            self.fallback()
            return ScriptedGrader().grade(
                concept=concept, question=question, expected=expected, answer=answer
            )
