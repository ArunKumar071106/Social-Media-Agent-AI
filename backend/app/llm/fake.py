"""Demo AI. Deterministic text, no network. Used by tests and when no Gemini key is configured."""

import struct
import zlib
from collections.abc import Callable
from typing import Any

from app.llm.base import Image, Prompt, T, Usage

ANGLES = [
    ("A practical starter guide to {t}", "Show the first three steps a small team can take this week."),
    ("Common mistakes with {t}", "Name the avoidable mistakes and give a simple fix for each."),
    ("{t}: questions to ask before you start", "Offer a short checklist that helps people decide."),
    ("How to explain {t} to your team", "Give plain-language wording people can reuse."),
    ("{t} in everyday work", "Walk through one ordinary working day and where it helps."),
]


class FakeLLM:
    # Tests replace a task's answer by adding to this dict: {task: fn(prompt) -> dict}
    overrides: dict[str, Callable[[Prompt], Any]] = {}
    calls: list[Prompt] = []

    def generate(
        self, prompt: Prompt, schema: type[T], fast: bool = False, image: Image | None = None
    ) -> tuple[T, Usage]:
        FakeLLM.calls.append(prompt)
        task = prompt.task.split(":")[0]
        fn = self.overrides.get(prompt.task) or self.overrides.get(task) or getattr(self, f"_{task}")
        return schema.model_validate(fn(prompt)), Usage("demo-ai", 0, 0)

    def read_page(self, prompt: Prompt, url: str) -> tuple[str, Usage]:
        FakeLLM.calls.append(prompt)
        text = "" if "unreadable" in url else "Demo notes. The page was not opened."
        return text, Usage("demo-ai", 0, 0)

    def create_image(self, prompt: Prompt, shape: str) -> tuple[bytes, Usage]:
        FakeLLM.calls.append(prompt)
        w, h = (int(n) for n in shape.split(":"))
        return _sample_png(640, 640 * h // w), Usage("demo-ai", 0, 0)

    def _alt_text(self, p: Prompt) -> dict:
        return {"alt_text": "Demo alt text: a plain colour gradient, used as a sample picture."}

    def _search_words(self, p: Prompt) -> dict:
        return {"searches": ["practical guide for small teams"]}

    def _research_extract(self, p: Prompt) -> dict:
        topics = p.context["brand"]["topics"] or ["your main topic"]
        return {
            "summary": f"Demo research for: {p.context['goal']}. Connect Gemini for real findings.",
            "findings": [
                {
                    "kind": "topic",
                    "title": f"Interest in {topics[0]}",
                    "summary": "Demo finding: practical, beginner-friendly explanations are a good fit.",
                    "source_ids": [0],
                },
                {
                    "kind": "audience",
                    "title": "Audience prefers short, useful posts",
                    "summary": "Demo finding: checklists and step-by-step posts are easy to save and share.",
                    "source_ids": [len(p.untrusted["sources"]) - 1],
                },
            ],
            "timing_hints": [],
        }

    def _strategy(self, p: Prompt) -> dict:
        pillars = p.context["brand"]["topics"] or ["your main topic"]
        ideas = []
        for i in range(p.context["ideas_wanted"]):
            pillar = pillars[i % len(pillars)]
            title, angle = ANGLES[(i + i // len(ANGLES)) % len(ANGLES)]
            ideas.append(
                {
                    "title": title.format(t=pillar),
                    "angle": angle,
                    "pillar": pillar,
                    "keywords": [pillar.lower(), "checklist", "how to"],
                    "scores": {
                        "relevance": 9 - i % 3,
                        "audience_fit": 8 - i % 2,
                        "trend_strength": 6 + i % 3,
                        "novelty": 7 - i % 4,
                        "effort": 3 + i % 4,
                    },
                }
            )
        return {"rationale": "Demo plan: practical topics that match the brand's themes.", "topics": ideas}

    def _creation(self, p: Prompt) -> dict:
        t = p.context["topic"]
        revised = "\n\nRevised to follow the review notes." if p.context.get("notes_to_address") else ""
        body = (
            f"{t['angle']}\n\n1. Write down the one problem you want to solve.\n"
            "2. Try the smallest version that could work.\n3. Review what happened, then decide what is next."
        )
        return {
            "title": t["title"],
            "hook": f"{t['title']}: start smaller than you think.",
            "body": body + revised,
            "caption": f"{t['title']}. {t['angle']}",
            "video_script": f"HOOK: {t['title']}?\nPOINTS: problem, small test, review.\nCTA: Save this for later.",
            "visual_brief": "Clean three-step graphic using brand colours and large readable numbers.",
        }

    def _optimization(self, p: Prompt) -> dict:
        skill = p.task.split(":")[1]
        change = {
            "seo": "Use the main keyword in the first sentence",
            "aeo": "Open with a direct one-sentence answer",
            "geo": "State the steps as clear, self-contained points",
        }[skill]
        return {
            "suggestions": [{"change": change, "reason": "Easier to find and quote", "impact": 4}],
        }

    def _apply_optimization(self, p: Prompt) -> dict:
        return p.context["draft"]

    def _adaptation(self, p: Prompt) -> dict:
        platform, m = p.task.split(":")[1], p.context["master"]
        tags = ["".join(w.title() for w in k.split()) for k in p.context["keywords"][:2]]
        brief = {"visual_brief": m["visual_brief"], "hashtags": tags}
        if platform == "x":
            return {"text": m["hook"][:200], **brief}
        if platform == "youtube":
            text = f"{m['hook']}\n\n{m['body']}"
            return {"title": m["title"][:100], "text": text, "script": m["video_script"], **brief}
        ending = {
            "instagram": "Save this for later.",
            "linkedin": "What would you add to this list?",
            "facebook": "Tell us how you would start.",
        }[platform]
        return {"text": f"{m['hook']}\n\n{m['body']}\n\n{ending}", **brief}

    def _improve(self, p: Prompt) -> dict:
        post, field = p.context["post"], p.task.split(":")[1]
        if field == "hashtags":
            return {"hashtags": [*post["hashtags"][:1], "SmallTeams"]}
        return {"text": f"Start small. {post[field]}"}

    def _style(self, p: Prompt) -> dict:
        everything = [e["id"] for e in p.untrusted["edits"]]
        return {
            "rules": [
                {
                    "rule": f"Demo rule {len(p.context['known_rules']) + 1}: keep captions short.",
                    "reason": "The captions were made shorter.",
                    "edits": everything,
                }
            ]
        }

    def _qa(self, p: Prompt) -> dict:
        return {"issues": []}

    def _insights(self, p: Prompt) -> dict:
        best = p.context["by_platform"][0]
        return {
            "insights": [
                {
                    "title": f"{best['label']} has the highest engagement rate so far",
                    "body": f"{best['engagement_rate']}% across {best['posts']} post(s). "
                    "This is a small sample, so treat it as a first signal.",
                }
            ]
        }


def _sample_png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + bytes((40 + 60 * y // height, 90 + 90 * y // height, 190)) * width for y in range(height))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
