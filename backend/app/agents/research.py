"""Research Agent (goal + model based). It uses only the links and notes the team added to the campaign.

It must not use Google Search. Google's terms do not allow its results to be rewritten, analysed, shared with a team
or kept, and that is what this agent does with its sources: https://aistudio.google.com/docs/terms
"""

from urllib.parse import urlsplit

from app.agents.outputs import ResearchBrief
from app.agents.runs import MeteredLLM
from app.llm.base import LLMError, Prompt

READ = """
You are the Research Agent for a brand's social media team. Read the one page you are given and write down
what helps with the campaign goal: facts, numbers, dates, trends, what competitors do, what the audience asks,
and evidence about when it is active. Use your own words and only what the page says. If it does not help, say so.
"""

EXTRACT = """
Turn the sources into structured findings. Each finding must be supported by the sources, and source_ids must
list the ids of the sources that support it. Give a timing hint only when a source contains evidence about
activity times; otherwise return an empty list.
"""


def run(llm: MeteredLLM, brand: dict, goal: str, platforms: list[str], links: list[str], notes: str) -> dict:
    context = {"brand": brand, "goal": goal, "platforms": platforms}
    pages = {url: llm.read_page(Prompt("research_read", READ, context), url) for url in links}
    result = {
        "links": [{"url": url, "read": bool(text)} for url, text in pages.items()],
        "summary": "",
        "findings": [],
        "timing_hints": [],
    }
    sources = [{"title": _title(url), "url": url, "text": text} for url, text in pages.items() if text]
    if notes:
        sources.append({"title": "Your team's notes", "url": "", "text": notes})
    if not sources:
        if links:
            raise LLMError(
                "None of the links could be read. They may need a sign-in or payment. "
                "Start a new campaign with other links, or paste the text as notes."
            )
        return result  # nothing was added, so there is nothing to report

    material = [{"id": n, **s} for n, s in enumerate(sources)]
    brief = llm.generate(
        Prompt("research_extract", EXTRACT, context, untrusted={"sources": material}), ResearchBrief, fast=True
    )
    findings = []
    for f in brief.findings:
        # The link comes from the team's own list, never from model-written text.
        used = [sources[i] for i in dict.fromkeys(f.source_ids) if 0 <= i < len(sources)]
        if used:
            cited = [{"title": s["title"], "url": s["url"]} for s in used]
            findings.append({"kind": f.kind, "title": f.title, "summary": f.summary, "sources": cited})
    return result | {
        "summary": brief.summary,
        "findings": findings,
        "timing_hints": [h.model_dump() for h in brief.timing_hints if h.platform in platforms],
    }


def _title(url: str) -> str:
    parts = urlsplit(url)
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    return (parts.hostname or url).removeprefix("www.") + (f": {last[:60]}" if last else "")
