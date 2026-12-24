"""SEO, AEO and GEO scores from fixed rules. The same text always gets the same score, and no model is asked.

A score says how much of the checklist a text meets. It does not predict rankings.
"""

import re
import unicodedata

from app.agents.skills import aeo, geo, seo
from app.platforms.specs import SPECS

SKILLS = {"seo": seo, "aeo": aeo, "geo": geo}
SHORT_SENTENCE = 25  # words
SHORT_ANSWER = 50
AVERAGE_SENTENCE = 20
WORDS_PER_KEYWORD = 40  # more often than this reads as stuffing

MARKER = re.compile(r"^\s*(?:(?:[-*–]|\(?\d{1,2}[.)])\s+|(?:[•✓✔✅👉➡▪]|\d\ufe0f?\u20e3)\ufe0f?\s*)(?=\S)")
SENTENCE_END = re.compile(r"(?<=[.!?।。！？])\s+|\n+")
SMALL = set("a an and at by for from how in into is of on or the to what when why with your".split())
VAGUE = {"it", "it's", "this", "that", "these", "those", "they", "they're"}


def _words(text: str) -> list[str]:
    """Split on spaces, not on letters, because vowel signs in Indian scripts do not count as letters."""

    def bare(word: str) -> str:
        while word and unicodedata.category(word[0])[0] in "PSZ":
            word = word[1:]
        while word and unicodedata.category(word[-1])[0] in "PSZ":
            word = word[:-1]
        return word

    return [w for raw in text.replace("’", "'").casefold().split() if (w := bare(raw))]


def _same(a: str, b: str) -> bool:
    """Equal, or the same word with another ending, such as tool and tools."""
    short, long = sorted((a, b), key=len)
    return a == b or (len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3)


def _mentions(text: str, keyword: str) -> bool:
    """All the words that matter, in any order."""
    there = _words(text)
    wanted = [w for w in _words(keyword) if w not in SMALL] or _words(keyword)
    return bool(wanted) and all(any(_same(w, t) for t in there) for w in wanted)


def _times(text: str, keyword: str) -> int:
    there, wanted = _words(text), _words(keyword)
    return sum(
        all(_same(a, b) for a, b in zip(there[i:], wanted, strict=False))
        for i in range(len(there) - len(wanted) + 1)
        if wanted
    )


def score(
    text: str,
    keywords: list[str],
    brand: str,
    has_sources: bool,
    title: str | None = None,
    hashtags: list[str] | None = None,
    most_hashtags: int | None = None,
    short_form: bool = False,
) -> dict[str, dict]:
    """`title` and `hashtags` are None where they do not exist. A check that does not apply is left out."""
    lines = [line for line in text.splitlines() if line.strip()]
    listed = sum(bool(MARKER.match(line)) for line in lines)
    plain = "\n".join(MARKER.sub("", line) for line in lines)
    sentences = [s for s in SENTENCE_END.split(plain) if _words(s)]
    first = sentences[0] if sentences else ""
    paragraph = next((p for p in re.split(r"\n\s*\n", text) if _words(p)), "")
    count = len(_words(text))
    main, related = (keywords[0], keywords[1:]) if keywords else ("", [])
    times = _times(plain, main) if main else 0

    checks: dict[str, list[tuple[str, int, bool]]] = {"seo": [], "aeo": [], "geo": []}
    if main and title is not None:
        checks["seo"].append((f'Main keyword "{main}" in the title', 25, _mentions(title, main)))
    if main:
        natural = _mentions(plain, main) and times <= max(2, count // WORDS_PER_KEYWORD)
        checks["seo"] += [
            (f'Main keyword "{main}" in the first sentence', 30, _mentions(first, main)),
            ("Main keyword used, but not too often", 15, natural),
        ]
    if related:
        checks["seo"].append(("At least one related keyword", 20, any(_mentions(plain, k) for k in related)))
    if hashtags is not None:
        label = f"1 to {most_hashtags} hashtags" if most_hashtags else "At least one tag"
        checks["seo"].append((label, 10, 1 <= len(hashtags) <= (most_hashtags or len(hashtags))))

    opening = " ".join([title or "", *sentences[:2]])
    checks["aeo"] = [
        (f"First sentence has {SHORT_SENTENCE} words or fewer", 25, 0 < len(_words(first)) <= SHORT_SENTENCE),
        ("Title or opening asks a question", 20, bool(re.search(r"[?？]", opening))),
        (f"First paragraph has {SHORT_ANSWER} words or fewer", 25, 0 < len(_words(paragraph)) <= SHORT_ANSWER),
    ]
    if not short_form:
        checks["aeo"].append(("Steps or a list that is easy to lift out", 30, listed >= 2))

    vague = any(_words(s)[0] in VAGUE for s in sentences)
    average = sum(len(_words(s)) for s in sentences) / len(sentences) if sentences else 0
    checks["geo"] = [
        (f"Names {brand}", 25, _mentions(text, brand)),
        ('No sentence starts with a vague word, such as "it" or "this"', 25, bool(sentences) and not vague),
        (f"Sentences average {AVERAGE_SENTENCE} words or fewer", 25, 0 < average <= AVERAGE_SENTENCE),
        ("The campaign has sources for its facts", 25, has_sources),
    ]
    return {
        key: {
            "label": SKILLS[key].NAME,
            "score": round(100 * sum(p for _, p, ok in found if ok) / sum(p for _, p, _ in found)) if found else None,
            "checks": [{"label": name, "points": points, "passed": ok} for name, points, ok in found],
        }
        for key, found in checks.items()
    }


def aims(platform: str, keywords: list[str], brand: str) -> list[str]:
    """Everything the text itself can meet, for the agent that writes it."""
    return [label for labels in missed(score_post(platform, {}, keywords, brand, True)).values() for label in labels]


def missed(scores: dict[str, dict]) -> dict[str, list[str]]:
    return {k: [c["label"] for c in s["checks"] if not c["passed"]] for k, s in scores.items()}


def score_draft(draft: dict, keywords: list[str], brand: str, has_sources: bool) -> dict[str, dict]:
    return score(f"{draft['hook']}\n\n{draft['body']}", keywords, brand, has_sources, title=draft["title"])


def score_post(platform: str, content: dict, keywords: list[str], brand: str, has_sources: bool) -> dict[str, dict]:
    fields = {f.key: f for f in SPECS[platform].fields}
    return score(
        content.get("text") or "",
        keywords,
        brand,
        has_sources,
        title=(content.get("title") or "") if "title" in fields else None,
        hashtags=content.get("hashtags") or [],
        most_hashtags=fields["hashtags"].suggested_items,
        short_form=(fields["text"].max_length or 0) <= 500,
    )
