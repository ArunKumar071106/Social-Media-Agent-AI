"""Quality Assurance Agent (rule based + goal based): hard rules in Python, then a claims check."""

import re

from app.agents.outputs import QAReview
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt
from app.platforms.specs import SPECS, rendered_text, x_length

INSTRUCTIONS = """
You are the Quality Assurance Agent. Compare every factual claim, number, quote and named example in the
posts with the research and brand profile. Report claims that are false or unsupported as errors, and
anything unclear, off-tone or sensitive as warnings. General advice and opinion need no source. Quote the
exact words. Return an empty list when there is nothing to report.
"""


def issue(message: str, severity: str = "error", source: str = "rule") -> dict:
    return {"severity": severity, "source": source, "message": message}


def check_rules(platform: str, content: dict, media: list, banned_words: list[str]) -> list[dict]:
    spec, found = SPECS[platform], []
    for f in spec.fields:
        value = content.get(f.key)
        if f.required and not value:
            found.append(issue(f"{f.label} is empty"))
        if f.kind == "list":
            count = len(value or [])
            if f.max_items and count > f.max_items:
                found.append(issue(f"{count} {f.label.lower()}; {spec.label} allows {f.max_items}"))
            elif f.suggested_items and count > f.suggested_items:
                found.append(
                    issue(f"{count} {f.label.lower()}; {f.suggested_items} or fewer works better", "warning")
                )
        elif f.max_length and value:
            text = rendered_text(platform, content) if f.key == "text" else value
            length = x_length(text) if platform == "x" and f.key == "text" else len(text)
            if length > f.max_length:
                found.append(issue(f"{f.label} is {length} characters; the limit is {f.max_length}"))
    if platform == "youtube" and sum(len(t) + 1 for t in content.get("hashtags") or []) > 500:
        found.append(issue("Tags are longer than 500 characters in total"))
    everything = " ".join(" ".join(v) if isinstance(v, list) else str(v) for v in content.values()).lower()
    everything += " " + " ".join(m.get("alt", "") for m in media).lower()
    for word in banned_words:
        if re.search(rf"(?<!\w){re.escape(word.lower())}(?!\w)", everything):
            found.append(issue(f'Uses the banned phrase "{word}"'))
    if any(m.get("content_type", "").startswith("image/") and not m.get("alt") for m in media):
        found.append(issue("An image has no alt text, so people who cannot see it will miss it", "warning"))
    if spec.media_note and not media:
        found.append(issue(spec.media_note, "warning"))
    return found


def report(issues: list[dict]) -> dict:
    return {"passed": not any(i["severity"] == "error" for i in issues), "issues": issues}


def blocking(qa: dict) -> list[str]:
    """Rule errors a platform would refuse. AI opinions never block a human's decision."""
    return [i["message"] for i in qa.get("issues", []) if i["source"] == "rule" and i["severity"] == "error"]


def run(llm: MeteredLLM, brand: dict, variants: dict[str, dict], research: list[dict]) -> dict[str, dict]:
    """`variants` maps platform to {"content", "media"}. Returns a report per platform."""
    issues = {p: check_rules(p, v["content"], v["media"], brand["banned_words"]) for p, v in variants.items()}
    if not any(f["sources"] for f in research):
        for found in issues.values():
            found.append(issue("This campaign has no sources, so check any facts yourself", "warning"))
    posts = {p: v["content"] for p, v in variants.items()}
    review = llm.generate(
        Prompt("qa", INSTRUCTIONS, {"brand": brand, "posts": posts}, {"research": research}),
        QAReview,
        fast=True,
    )
    for i in review.issues:
        if i.platform in issues:
            issues[i.platform].append(issue(f'"{i.quote}": {i.problem}', i.severity, "ai"))
    return {p: report(found) for p, found in issues.items()}
