"""Platform Adaptation Agent (goal based): one native version per platform."""

from app.agents.outputs import variant_schema
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt
from app.platforms.specs import SPECS

INSTRUCTIONS = """
You are the Platform Adaptation Agent. Rewrite the master content as a native {label} post, not a copy
paste. {guidance} Respect every length limit in the schema. Put hashtags only in the hashtags field,
without the # sign. Add no facts that are not in the master content.
"""


def run(llm: MeteredLLM, brand: dict, platform: str, master: dict, keywords: list[str], notes: str) -> dict:
    spec = SPECS[platform]
    context = {"brand": brand, "master": master, "keywords": keywords}
    if notes:
        context["notes_to_address"] = notes
    prompt = Prompt(f"adaptation:{platform}", INSTRUCTIONS.format(label=spec.label, guidance=spec.guidance), context)
    return llm.generate(prompt, variant_schema(platform)).model_dump()
