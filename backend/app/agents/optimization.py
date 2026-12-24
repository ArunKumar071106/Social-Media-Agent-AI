"""Content Optimisation Agent (goal + utility based): SEO, AEO and GEO skills, then one careful edit."""

from app.agents.outputs import MasterContent, SkillReview
from app.agents.runs import MeteredLLM
from app.agents.visibility import SKILLS, missed, score_draft
from app.llm.base import Prompt

MAX_CHANGES = 6

REVIEW = """
You are one skill of the Content Optimisation Agent. Suggest at most 4 specific changes to the draft for this
skill only, each with its likely impact from 1 to 5. `missed_checks` lists fixed rules the draft does not meet yet.
Start with those, unless meeting one would make the text worse or untrue.
"""
APPLY = """
You are the Content Optimisation Agent. Apply the selected changes to the draft. Keep the brand's tone,
the meaning and the length. People come first: skip a change if it would make the text read worse. Add no
new facts. Follow every rule in the brand's `style_rules`, unless it would break a length limit
or make something untrue. Return the complete revised draft.
"""


def run(llm: MeteredLLM, brand: dict, keywords: list[str], draft: dict, research: list[dict]) -> dict:
    context = {"brand": brand, "keywords": keywords, "draft": draft}
    has_sources = any(f["sources"] for f in research)
    before = score_draft(draft, keywords, brand["name"], has_sources)
    todo = missed(before)
    reviews = {
        key: llm.generate(
            Prompt(
                f"optimization:{key}",
                REVIEW + skill.INSTRUCTIONS,
                context | {"missed_checks": todo[key]},
                {"research": research},
            ),
            SkillReview,
            fast=True,
        )
        for key, skill in SKILLS.items()
    }
    changes = sorted(
        ({"skill": k, **s.model_dump()} for k, r in reviews.items() for s in r.suggestions),
        key=lambda c: c["impact"],
        reverse=True,
    )[:MAX_CHANGES]
    master = draft
    if changes:
        prompt = Prompt("apply_optimization", APPLY, context | {"changes": changes}, {"research": research})
        master = llm.generate(prompt, MasterContent).model_dump()
    after = score_draft(master, keywords, brand["name"], has_sources)
    return {
        "master": master,
        "report": {
            # Of the main draft, around the changes below. Finished posts are scored when shown, see visibility.py.
            "draft_scores": {k: [before[k]["score"], after[k]["score"]] for k in before},
            "applied": changes,
        },
    }
