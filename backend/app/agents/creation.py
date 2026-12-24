"""Content Creation Agent (goal based): writes the master post every platform version comes from."""

from app.agents.outputs import MasterContent
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt

INSTRUCTIONS = """
You are the Content Creation Agent. Write one master piece about the topic in the brand's tone, for its
audience. Be specific and useful; no filler, no hype, no banned words. Write in the language the brand
uses. Stay with one idea.
Follow every rule in the brand's `style_rules`, unless it would break a length limit or make something untrue.
The hook is one short line that names a problem, a question or a surprising fact from
the research. Every factual claim must come from the research. Write a short video script with a hook, main points
and a call to action, and a visual brief for one simple image: the subject, the setting, the
mood and the colours, with no text in the picture.
If `notes_to_address` is present, revise `previous_draft` and address every note.
"""


def run(
    llm: MeteredLLM, brand: dict, goal: str, topic: dict, research: list[dict], notes: str, previous: dict
) -> dict:
    context = {"brand": brand, "goal": goal, "topic": topic}
    if notes:
        context |= {"notes_to_address": notes, "previous_draft": previous}
    prompt = Prompt("creation", INSTRUCTIONS, context, untrusted={"research": research})
    return llm.generate(prompt, MasterContent).model_dump()
