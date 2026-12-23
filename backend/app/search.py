"""Suggests links for a campaign with Tavily. A person picks which ones the agents may read.

Tavily may use what it receives to train its models, so only short search words leave the app: never the goal as
written, the team's notes, the brand profile or a client's name. Suggestions are not stored.
"""

import re
from collections import Counter
from itertools import chain, zip_longest
from urllib.parse import urlsplit

import httpx

from app.agents.outputs import SearchPlan
from app.agents.runs import MeteredLLM
from app.config import get_settings
from app.llm.base import Prompt
from app.schemas import public_page

TAVILY = "https://api.tavily.com/search"
MAX_LINKS, MAX_PER_SITE, MAX_SEARCHES = 5, 2, 3
# Gemini cannot read these, or they are posts rather than sources.
SKIP = (
    "youtube.com", "youtu.be", "facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com",
    "tiktok.com", "pinterest.com", "reddit.com", "quora.com", "threads.net",
)  # fmt: skip

INSTRUCTIONS = """
Write 1 to 3 short web searches that would find trustworthy articles, guides, reports or official pages for this
campaign goal. Use 3 to 8 general words each. The searches go to an outside company, so describe the subject only:
leave out names of the brand, clients, people and private projects, and any figures from the goal.
"""


class SearchFailed(RuntimeError):
    """Shown to the person who clicked the button."""


def available() -> bool:
    s = get_settings()
    return bool(s.tavily_api_key) or not s.use_gemini


def find_links(llm: MeteredLLM, names: list[str], goal: str) -> dict:
    """`names` are the brand and client names that must not leave the app."""
    plan = llm.generate(Prompt("search_words", INSTRUCTIONS, {"goal": goal}), SearchPlan, fast=True)
    words = [re.sub(r"\s+", " ", s).strip()[:100] for s in plan.searches]
    searches = [w for w in dict.fromkeys(words) if w and not any(_names(n, w) for n in names)][:MAX_SEARCHES]
    if not searches:
        raise SearchFailed("Every search named your brand, so none was sent. Describe the subject in the goal.")
    if get_settings().use_gemini:
        with httpx.Client(timeout=20) as http:
            found = [_tavily(http, s) for s in searches]
    else:
        found = [_samples()]
    return {"searches": searches, "links": _pick(found)}


def _names(name: str, text: str) -> bool:
    if re.search(rf"(?<!\w){re.escape(name.strip())}(?!\w)", text, re.IGNORECASE):
        return True
    joined = [re.sub(r"[\W_]", "", t).lower() for t in (name, text)]
    return len(joined[0]) >= 5 and joined[0] in joined[1]  # "Code Dock" for CodeDock


def _tavily(http: httpx.Client, words: str) -> list[dict]:
    try:
        r = http.post(
            TAVILY,
            headers={"Authorization": f"Bearer {get_settings().tavily_api_key}"},
            json={"query": words, "max_results": 8, "search_depth": "basic", "exclude_domains": list(SKIP)},
        )
    except httpx.HTTPError as exc:
        raise SearchFailed("The search service did not answer. Try again, or add links yourself.") from exc
    if r.status_code == 401:
        raise SearchFailed("The search service refused the key. Check TAVILY_API_KEY in .env.")
    if r.status_code in (429, 432, 433):
        raise SearchFailed("The search limit is used up for now. Try later, or add links yourself.")
    try:
        results = r.json()["results"] if r.status_code == 200 else None
    except (ValueError, KeyError, TypeError):
        results = None
    if not isinstance(results, list):
        raise SearchFailed(f"The search service had a problem ({r.status_code}). Try again, or add links yourself.")
    return [x for x in results if isinstance(x, dict)]


def _pick(found: list[list[dict]]) -> list[dict]:
    """Takes the best result of every search in turn, so one search cannot fill the list."""
    links, sites, seen = [], Counter(), set()
    for x in chain.from_iterable(zip_longest(*found)):
        url = str((x or {}).get("url") or "")
        try:
            public_page(url)
        except ValueError:
            continue
        parts = urlsplit(url)
        site = parts.hostname.removeprefix("www.")
        page = (site, parts.path.rstrip("/"), parts.query)
        skipped = any(site == s or site.endswith("." + s) for s in SKIP)
        if skipped or page in seen or sites[site] >= MAX_PER_SITE:
            continue
        seen.add(page)
        sites[site] += 1
        text = re.sub(r"\s+", " ", str(x.get("content") or "")).strip()
        links.append({"url": url, "title": str(x.get("title") or site)[:200], "site": site, "text": text[:240]})
    return links[:MAX_LINKS]


def _samples() -> list[dict]:
    pages = ("example.com/sample-1", "example.com/sample-2", "example.org/sample-3")
    return [
        {"url": f"https://{p}", "title": f"Sample article {n}", "content": "Demo link. Not a real page."}
        for n, p in enumerate(pages, 1)
    ]
