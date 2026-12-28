from __future__ import annotations

from typing import Optional

from sia.models.entities import Concept, MasteryState
from sia.models.value_objects import (
    MasteryBand,
    TeachingApproach,
)
from sia.services.ports import (
    CheckQuestion,
    ExplanationStream,
    Lesson,
)

from .prompts import (
    _STUDY_HINT,
)
from .provider_common import _without_phase, _words

# -- the scripted tutor -----------------------------------------------------

_SCRIPTED_SHAPE = {
    TeachingApproach.DEFINITION.value: (
        "Here it is in the plainest form I have.\n\n"
        "{description}\n\n"
        "Read it twice. The first clause says what it is, the second says where "
        "it applies. If you can say it back in one sentence without the words "
        '"thing" or "stuff", you have it.'
    ),
    TeachingApproach.WORKED_EXAMPLE.value: (
        "A worked example needs a case, and this tutor only has the concept "
        "record, so the case is yours to pick.\n\n"
        "{description}\n\n"
        "Do this now: name one thing you built or used this week, and point at "
        "{name} inside it. Then say what would have broken without it. That is "
        "the walk-through."
    ),
    TeachingApproach.ANALOGY.value: (
        "An analogy is a mapping, and the useful half is where it breaks.\n\n"
        "{description}\n\n"
        "Finish this: {name} is to a system what ____ is to ____. Then, "
        "immediately, say where that mapping stops being true. The second half "
        "is the part that teaches you something."
    ),
    TeachingApproach.CODE.value: (
        "Code would be five lines here, and this tutor cannot run it for you.\n\n"
        "{description}\n\n"
        "Write the smallest program that shows {name}, print one intermediate "
        "value, and predict the output before you run it. If the prediction is "
        "wrong, you have found the exact thing to study."
    ),
    TeachingApproach.COUNTER_EXAMPLE.value: (
        "Counter-examples teach the boundary, which is the part people skip.\n\n"
        "{description}\n\n"
        "Find a case where the rule looks like it applies and does not. Ask "
        "what has to be true for {name} to work at all. Whatever that is, that "
        "is the concept."
    ),
    TeachingApproach.SOCRATIC.value: (
        "Three questions, no answers. Answer them before reading on.\n\n"
        "{description}\n\n"
        "1. What does {name} solve that a simpler approach does not?\n"
        "2. What breaks first if you get it wrong?\n"
        "3. Where would you expect to see it in something you have already used?\n\n"
        "All three: you know it. Only the first: you know the definition."
    ),
}

_SCRIPTED_EDGE = (
    "\n\nAt depth {depth}: also work out the failure mode. What does {name} look "
    "like when it is half-applied, and how would you notice?"
)

_SCRIPTED_QUESTION = {
    TeachingApproach.DEFINITION.value: (
        "In one or two sentences, define {name} and say what problem it solves."
    ),
    TeachingApproach.WORKED_EXAMPLE.value: (
        "Walk through one concrete case of {name}, step by step, and say what "
        "each step does."
    ),
    TeachingApproach.ANALOGY.value: (
        "Explain {name} with an analogy, then say exactly where the analogy "
        "breaks down."
    ),
    TeachingApproach.CODE.value: (
        "Write or describe the smallest piece of code that shows {name}, and say "
        "what it prints."
    ),
    TeachingApproach.COUNTER_EXAMPLE.value: (
        "Describe a case where {name} does not apply, or where the obvious rule "
        "fails, and say why."
    ),
    TeachingApproach.SOCRATIC.value: (
        "Without repeating the definition: why does {name} exist, and what "
        "breaks without it?"
    ),
}


class ScriptedTutor:
    """Deterministic teaching text. No network, no key.

    It does not invent a worked example or a code listing, because it has none:
    it puts the concept record into the shape of the chosen approach and tells
    the learner what to do in that shape. The approach itself is real - the
    policy chose it, and the question that follows is written for it.
    """

    backend = "scripted"

    def stream_explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        learner_brief: str = "",
    ) -> ExplanationStream:
        body = self.render(
            concept=concept, mastery=mastery, approach=approach, depth=depth
        )
        return ExplanationStream(tokens=iter(_words(body)), source=self.backend)

    def render(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
    ) -> str:
        shape = _SCRIPTED_SHAPE.get(
            approach, _SCRIPTED_SHAPE[TeachingApproach.DEFINITION.value]
        )
        band = mastery.band if mastery else MasteryBand.UNSEEN
        score = f"mastery {mastery.score:.2f}" if mastery else "no estimate yet"
        parts = [
            f"{concept.name}\n\n",
            shape.format(description=concept.description, name=concept.name),
        ]
        if depth >= 4:
            parts.append(_SCRIPTED_EDGE.format(depth=depth, name=concept.name))
        parts.append(f"\n\nWhere you are: {band.value} ({score}). {_STUDY_HINT[band]}")
        parts.append(
            "\n\nScripted tutor: this is your concept record in the shape of a "
            "lesson. With a model key it writes the lesson instead."
        )
        return "".join(parts)

    def check_question(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        explanation: str = "",
    ) -> CheckQuestion:
        template = _SCRIPTED_QUESTION.get(
            approach, _SCRIPTED_QUESTION[TeachingApproach.DEFINITION.value]
        )
        return CheckQuestion(
            prompt=template.format(name=concept.name),
            expected=_without_phase(concept.description),
            difficulty=max(1, min(5, depth)),
            source=self.backend,
        )

    def explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
    ) -> Lesson:
        body = self.render(
            concept=concept, mastery=mastery, approach=approach, depth=depth
        )
        return Lesson(
            concept_slug=concept.slug,
            title=concept.name,
            body=body,
            source=self.backend,
            approach=approach,
            depth=depth,
        )


# -- the model tutor --------------------------------------------------------
