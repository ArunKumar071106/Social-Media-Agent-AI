"""Content Optimisation Agent (goal + utility based): SEO, AEO and GEO skills, then one careful edit."""

from app.agents.outputs import MasterContent, SkillReview
from app.agents.runs import MeteredLLM
from app.agents.skills import aeo, geo, seo
from app.llm.base import Prompt

SKILLS = {"seo": seo, "aeo": aeo, "geo": geo}
MAX_CHANGES = 6

REVIEW = """
You are one skill of the Content Optimisation Agent. Score the draft from 0 to 100 for this skill only and
suggest at most 4 specific changes, each with its likely impact from 1 to 5.
"""
APPLY = """
You are the Content Optimisation Agent. Apply the selected changes to the draft. Keep the brand's tone,
the meaning and the length. People come first: skip a change if it would make the text read worse. Add no
new facts. Return the complete revised draft.
"""


def run(llm: MeteredLLM, brand: dict, keywords: list[str], draft: dict, research: list[dict]) -> dict:
    context = {"brand": brand, "keywords": keywords, "draft": draft}
    reviews = {
        key: llm.generate(
            Prompt(f"optimization:{key}", REVIEW + skill.INSTRUCTIONS, context, {"research": research}),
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
    return {
        "master": master,
        "report": {
            # Scores describe the draft before the changes below were applied.
            "scores": {k: {"label": SKILLS[k].NAME, "score": r.score} for k, r in reviews.items()},
            "applied": changes,
        },
    }
