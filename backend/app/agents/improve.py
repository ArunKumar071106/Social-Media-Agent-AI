"""Suggests a better version of one part of a post. A person decides whether to keep it."""

from app.agents.outputs import ImprovedTags, ImprovedText
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt
from app.platforms.specs import SPECS

FIELDS = ("title", "text", "hashtags")

TEXT = """
You are the Content Creation Agent. Improve only the {label} of this {platform} post. {guidance}
Make the first line earn attention, cut filler, and keep one clear idea. Keep the brand's tone, the language and the
meaning. Use only facts that are already in the post or the research. Do not add hashtags to it.{limit}
If `wish` is present, follow it.
Follow the brand's `style_rules` too, unless the wish says otherwise.
"""
TAGS = """
You are the Content Creation Agent. Suggest better {label} for this {platform} post. {guidance}
Pick specific ones that people interested in this exact subject follow or search for. Avoid broad ones such as
technology, business or innovation. No # sign and no spaces inside one. If `wish` is present, follow it.
Follow the brand's `style_rules` too, unless the wish says otherwise.
"""


def run(
    llm: MeteredLLM, brand: dict, platform: str, field: str, draft: dict, wish: str, research: list
) -> str | list:
    spec = SPECS[platform]
    f = next(f for f in spec.fields if f.key == field)
    limit = f" It can have at most {f.max_length} characters." if f.max_length else ""
    names = {"label": f.label.lower(), "platform": spec.label, "guidance": spec.guidance}
    context = {"brand": brand, "post": draft} | ({"wish": wish} if wish else {})
    if field == "hashtags":
        prompt = Prompt("improve:hashtags", TAGS.format(**names), context, {"research": research})
        tags = llm.generate(prompt, ImprovedTags, fast=True).hashtags
        cleaned = (t.replace("#", "").replace(",", " ").strip() for t in tags)
        return [t for t in dict.fromkeys(cleaned) if t][: f.max_items]
    prompt = Prompt(f"improve:{field}", TEXT.format(**names, limit=limit), context, {"research": research})
    return llm.generate(prompt, ImprovedText).text.strip()
