from __future__ import annotations

from typing import Optional

from sia.models.entities import Concept, PracticeItem
from sia.services.ports import (
    Demo,
)

from .provider_common import PROVIDER_ERRORS, GroqAdapter
from .provider_outputs import DemoOutput

# -- demos -----------------------------------------------------------------

_DEMO_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta charset="utf-8">
<title>{title}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; background: #0A0A0A; color: #e8e8e8;
         font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  main {{ max-width: 640px; margin: 0 auto; padding: 28px 22px 36px; }}
  .kicker {{ font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
             color: #9e0000; margin: 0 0 8px; }}
  h1 {{ font-size: 26px; margin: 0 0 10px; font-weight: 600; }}
  .lede {{ color: #b8b8b8; line-height: 1.6; margin: 0 0 22px; }}
  .card {{ border: 1px solid #262626; border-radius: 14px; padding: 18px;
           background: #121212; }}
  .label {{ font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
            color: #7a7a7a; margin: 0 0 10px; }}
  .q {{ font-size: 15px; line-height: 1.6; margin: 0 0 16px; }}
  summary {{ background: #9e0000; color: #fff; border: 0; border-radius: 20px;
            padding: 9px 18px; font-size: 13px; cursor: pointer; }}
  summary:hover {{ background: #bb1111; }}
  .a {{ margin: 16px 0 0; padding: 12px 14px; border-left: 2px solid #9e0000;
        background: #171717; border-radius: 0 10px 10px 0; line-height: 1.6; }}
  .foot {{ color: #6a6a6a; font-size: 12px; line-height: 1.6; margin: 22px 0 0; }}
</style>
</head>
<body>
<main>
  <p class="kicker">SIA demo</p>
  <h1>{title}</h1>
  <p class="lede">{description}</p>
  <section class="card">
    <p class="label">Try it</p>
    <p class="q">{question}</p>
    <details><summary>Show the answer</summary><p class="a">{answer}</p></details>
  </section>
  <p class="foot">Source: {source}</p>
</main>

</body>
</html>
"""


def render_card(title, example, question, answer, source):
    from html import escape

    return _DEMO_PAGE.format(
        title=escape(title),
        description=escape(example),
        question=escape(question),
        answer=escape(answer),
        source=escape(source),
    )


class ScriptedDemoRenderer:
    """Builds a working demo page out of the concept record. No network, no key."""

    backend = "scripted"

    def render(self, *, concept: Concept, item: Optional[PracticeItem] = None) -> Demo:

        question = (
            item.prompt
            if item is not None
            else f"In one sentence, what is {concept.name}?"
        )
        answer = item.answer if item is not None else concept.description
        card = DemoOutput(
            example=concept.description or concept.name,
            question=question,
            answer=answer or concept.name,
        )
        code = render_card(
            concept.name, card.example, card.question, card.answer, self.backend
        )
        return Demo(
            title=concept.name,
            description=f"A one-card demo of {concept.name}, built from the concept record.",
            component_type="html",
            code=code,
            source=self.backend,
            card={"type": "study-card.v1", **card.model_dump()},
        )


class GroqDemoRenderer(GroqAdapter):
    """Generate validated card content. The application owns all markup."""

    backend = "groq"

    def render(self, *, concept: Concept, item: Optional[PracticeItem] = None) -> Demo:
        from .prompts import demo_prompt

        try:
            card = self.structured(demo_prompt(concept, item), DemoOutput, 0.3)
            code = render_card(
                concept.name, card.example, card.question, card.answer, self.backend
            )
        except PROVIDER_ERRORS:
            self.fallback()
            return ScriptedDemoRenderer().render(concept=concept, item=item)
        return Demo(
            title=concept.name,
            description=f"A written demo of {concept.name}.",
            component_type="html",
            code=code,
            source=self.backend,
            card={"type": "study-card.v1", **card.model_dump()},
        )
