"""Learns the brand's style from what people changed. It only suggests rules: a person decides which ones count."""

import hashlib
import json
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.agents.outputs import StyleSuggestions
from app.agents.runs import MeteredLLM
from app.llm.base import Prompt
from app.models import AiDraft, ContentVariant, StyleRule, VariantStatus

V = VariantStatus
ACCEPTED = (V.APPROVED, V.SCHEDULED, V.PUBLISHING, V.PUBLISHED, V.NEEDS_ATTENTION, V.FAILED)
COMPARED = ("title", "text", "hashtags")
MAX_EDITS = 10  # in one request
MAX_NEW = 3
MAX_ACTIVE = 20

INSTRUCTIONS = """
You learn how a brand likes its posts written. Each edit shows what an agent wrote and what a person changed it to
before approving it. Suggest at most 3 short rules about style that would have made these changes unnecessary.
A rule is one instruction, at most 150 characters, that fits future posts on any subject: tone, length, structure,
openings, emoji, punctuation, word choice or hashtags. Leave out facts, corrections
and anything about one subject only.
`edits` lists the ids of the edits that show the rule. Prefer rules that several edits show. Do not repeat or reword
anything in `known_rules`. If there is no clear pattern, return an empty list. In `reason`,
say in one plain sentence what the person changed.
"""


def remember(db: Session, variant: ContentVariant) -> None:
    """Keeps what the agent wrote, beside the post, so the post and its approval are never touched."""
    values = {"brand_id": variant.brand_id, "content": variant.content, "learned": ""}
    db.execute(
        insert(AiDraft)
        .values(variant_id=variant.id, **values)
        .on_conflict_do_update(index_elements=[AiDraft.variant_id], set_=values)
    )


def _compared(content: dict) -> dict:
    return {k: content[k] for k in COMPARED if content.get(k)}


def _mark(content: dict) -> str:
    return hashlib.sha256(json.dumps(_compared(content), sort_keys=True).encode()).hexdigest()


def new_edits(db: Session, brand_id: uuid.UUID) -> list[tuple[AiDraft, ContentVariant]]:
    """Approved posts whose words a person changed, and that no suggestion has used yet. Newest first."""
    rows = db.execute(
        select(AiDraft, ContentVariant)
        .join(ContentVariant, ContentVariant.id == AiDraft.variant_id)
        .where(
            AiDraft.brand_id == brand_id,
            ContentVariant.status.in_(ACCEPTED),
            ContentVariant.content != AiDraft.content,
        )
        .order_by(ContentVariant.updated_at.desc())
    ).all()
    return [(d, v) for d, v in rows if _compared(d.content) != _compared(v.content) and d.learned != _mark(v.content)]


def collect(db: Session, brand_id: uuid.UUID) -> list[dict]:
    return [
        {
            "variant_id": v.id,
            "mark": _mark(v.content),
            "platform": v.platform,
            "agent_wrote": _compared(d.content),
            "person_approved": _compared(v.content),
        }
        for d, v in new_edits(db, brand_id)[:MAX_EDITS]
    ]


def run(llm: MeteredLLM, edits: list[dict], known: list[str]) -> list[dict]:
    shown = [
        {"id": n, **{k: e[k] for k in ("platform", "agent_wrote", "person_approved")}} for n, e in enumerate(edits)
    ]
    prompt = Prompt("style", INSTRUCTIONS, {"known_rules": known}, {"edits": shown})
    seen, result = {r.casefold() for r in known}, []
    for r in llm.generate(prompt, StyleSuggestions, fast=True).rules:
        text = " ".join(r.rule.split())[:200]
        backing = {i for i in r.edits if 0 <= i < len(edits)}
        if text and backing and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append({"text": text, "reason": r.reason.strip()[:500], "seen_in": len(backing), "of": len(edits)})
    return result[:MAX_NEW]


def save(db: Session, brand_id: uuid.UUID, edits: list[dict], rules: list[dict]) -> None:
    for rule in rules:
        db.execute(insert(StyleRule).values(brand_id=brand_id, **rule).on_conflict_do_nothing())
    for e in edits:
        if draft := db.get(AiDraft, e["variant_id"]):
            draft.learned = e["mark"]


def active_rules(db: Session, brand_id: uuid.UUID) -> list[str]:
    rows = select(StyleRule.text).where(StyleRule.brand_id == brand_id, StyleRule.status == "active")
    return list(db.scalars(rows.order_by(StyleRule.created_at, StyleRule.id)))
