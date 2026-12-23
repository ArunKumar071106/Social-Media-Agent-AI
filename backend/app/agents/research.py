"""Research Agent (goal + model based): trends, competitors, topics and audience habits."""

from app.agents.outputs import ResearchBrief
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt

SEARCH = """
You are the Research Agent for a brand's social media team. Search the web for current, reliable
information that helps with the campaign goal. Cover: recent industry trends, what the named competitors
are publishing, questions the audience is asking, and any evidence about when this audience is active on
the requested platforms. Prefer primary and recent sources and mention dates. Avoid topics the brand has
covered recently. Say so plainly when you find no good evidence.
"""

EXTRACT = """
Turn the research notes into structured findings. Each finding must be supported by the notes. In
source_ids, list only numbers that appear as [n] markers beside the supporting text. Give a timing hint
only when the notes contain evidence about activity times; otherwise return an empty list.
"""


def run(llm: MeteredLLM, brand: dict, goal: str, platforms: list[str]) -> dict:
    context = {"brand": brand, "goal": goal, "platforms": platforms}
    grounded = llm.research(Prompt("research", SEARCH, context))
    brief = llm.generate(
        Prompt("research_extract", EXTRACT, context, untrusted={"notes": grounded.text}),
        ResearchBrief,
        fast=True,
    )

    def sources(ids: list[int]) -> list[dict]:
        # Links come from the search result itself, never from model-written text.
        valid = [grounded.sources[i] for i in dict.fromkeys(ids) if 0 <= i < len(grounded.sources)]
        return [{"title": s.title, "url": s.url} for s in valid if s.url.startswith(("https://", "http://"))]

    return {
        "summary": brief.summary,
        "findings": [
            {"kind": f.kind, "title": f.title, "summary": f.summary, "sources": sources(f.source_ids)}
            for f in brief.findings
        ],
        "timing_hints": [h.model_dump() for h in brief.timing_hints if h.platform in platforms],
    }
