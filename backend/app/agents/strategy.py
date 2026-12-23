"""Strategy Agent (goal + utility based): the model proposes and scores, plain Python decides."""

from app.agents.outputs import StrategyProposal, TopicIdea
from app.agents.runs import MeteredLLM
from app.llm.base import LLMError, Prompt

WEIGHTS = {"relevance": 0.35, "audience_fit": 0.25, "trend_strength": 0.20, "novelty": 0.10, "effort": 0.10}

INSTRUCTIONS = """
You are the Strategy Agent. Propose distinct content topics that move the campaign goal forward. Return
exactly `ideas_wanted` topics. Copy `pillar` exactly from the brand topics. Base trend_strength on the
research provided and score it low when evidence is thin. Avoid repeating recent content.
Each topic is one clear idea for one kind of reader. The title states the point in plain words, and the angle says
what the reader will know or be able to do afterwards. Avoid broad titles such as "The future of AI".
Score honestly; do not make everything a 9.
"""


def utility(idea: TopicIdea, learned: dict[str, float]) -> dict:
    scores = idea.scores.model_dump()
    base = sum(w * ((10 - scores[k]) if k == "effort" else scores[k]) for k, w in WEIGHTS.items())
    factor = learned.get(idea.pillar, 1.0)
    return {"scores": scores, "learned_factor": round(factor, 2), "total": round(base * factor, 2)}


def run(llm: MeteredLLM, brand: dict, goal: str, count: int, research: dict, learned: dict[str, float]) -> dict:
    context = {"brand": brand, "goal": goal, "ideas_wanted": count * 2}
    proposal = llm.generate(
        Prompt("strategy", INSTRUCTIONS, context, untrusted={"research": research}), StrategyProposal
    )
    unique = {t.title.strip().lower(): t for t in proposal.topics}
    ranked = sorted(
        ({**t.model_dump(exclude={"scores"}), "utility": utility(t, learned)} for t in unique.values()),
        key=lambda t: t["utility"]["total"],
        reverse=True,
    )
    if len(ranked) < count:
        raise LLMError(f"Strategy returned {len(ranked)} distinct topics but {count} were needed")
    return {"rationale": proposal.rationale, "chosen": ranked[:count], "not_chosen": ranked[count:]}
