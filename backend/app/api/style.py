import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.agents import style
from app.agents.runs import agent_run
from app.db import get_db
from app.llm.base import LLMError, explain
from app.models import Brand, Role, StyleRule, User
from app.schemas import StyleRuleCreate, StyleRuleUpdate
from app.security import current_user, require_brand

router = APIRouter(prefix="/api", tags=["style"])


def _style_json(db: Session, brand_id: uuid.UUID) -> dict:
    rows = db.scalars(
        select(StyleRule)
        .where(StyleRule.brand_id == brand_id, StyleRule.status != "dismissed")
        .order_by(StyleRule.created_at, StyleRule.id)
    )
    keys = ("id", "text", "reason", "seen_in", "of", "status")
    return {
        "rules": [{k: getattr(r, k) for k in keys} for r in rows],
        "new_edits": len(style.new_edits(db, brand_id)),
    }


def _room_for_one_more(db: Session, brand_id: uuid.UUID) -> None:
    db.get(Brand, brand_id, with_for_update=True)
    active = select(func.count()).where(StyleRule.brand_id == brand_id, StyleRule.status == "active")
    if db.scalar(active) >= style.MAX_ACTIVE:
        raise HTTPException(409, f"A brand can have {style.MAX_ACTIVE} style rules. Remove one first.")


@router.get("/brands/{brand_id}/style")
def get_style(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    return _style_json(db, brand_id)


@router.post("/brands/{brand_id}/style/suggest")
def suggest_rules(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One request for up to 10 edited posts. The agents use nothing from it until a person accepts a rule."""
    timezone = require_brand(db, user, brand_id, Role.EDITOR).timezone
    edits = style.collect(db, brand_id)
    if not edits:
        raise HTTPException(409, "There are no new edits to learn from. Edit a post and approve it first.")
    known = list(db.scalars(select(StyleRule.text).where(StyleRule.brand_id == brand_id)))
    db.rollback()  # do not hold a connection while waiting for the model
    try:
        with agent_run("style", brand_id, quick=True) as llm:
            rules = style.run(llm, edits, known)
    except LLMError as exc:
        raise HTTPException(502, explain(exc, timezone)) from exc
    style.save(db, brand_id, edits, rules)
    db.commit()
    return {"found": len(rules), **_style_json(db, brand_id)}


@router.post("/brands/{brand_id}/style", status_code=201)
def add_rule(
    brand_id: uuid.UUID, body: StyleRuleCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    require_brand(db, user, brand_id, Role.EDITOR)
    same = select(StyleRule).where(StyleRule.brand_id == brand_id, StyleRule.text == body.text)
    rule = db.scalar(same)
    if rule is None or rule.status != "active":
        _room_for_one_more(db, brand_id)
        rule = rule or StyleRule(brand_id=brand_id, text=body.text)
        rule.status = "active"
        db.add(rule)
        audit.record(db, "style_rule_added", brand_id=brand_id, user_id=user.id, text=body.text)
        db.commit()
    return _style_json(db, brand_id)


@router.put("/style-rules/{rule_id}")
def decide_rule(
    rule_id: uuid.UUID, body: StyleRuleUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    rule = db.get(StyleRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Not found")
    require_brand(db, user, rule.brand_id, Role.EDITOR)
    brand_id = rule.brand_id
    if body.status == "active" and rule.status != "active":
        _room_for_one_more(db, brand_id)
    if body.text != rule.text and db.scalar(
        select(StyleRule.id).where(StyleRule.brand_id == brand_id, StyleRule.text == body.text)
    ):
        raise HTTPException(409, "There is already a rule with these words")
    # Dismissed rules are kept, so the agent does not suggest them again.
    rule.text, rule.status = body.text, body.status
    audit.record(db, f"style_rule_{body.status}", brand_id=brand_id, user_id=user.id, text=body.text)
    db.commit()
    return _style_json(db, brand_id)
