import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import review
from app.agents import improve, style
from app.agents.quality import blocking, check_rules
from app.agents.runs import agent_run
from app.agents.suggestions import suggestions_for
from app.agents.visibility import score_post
from app.db import get_db
from app.graphs.context import brand_context, research_context
from app.llm.base import LLMError, explain
from app.models import (
    Approval,
    AuditLog,
    ContentItem,
    ContentVariant,
    ItemStatus,
    PlatformConnection,
    Publication,
    Role,
    Schedule,
    User,
    VariantStatus,
)
from app.platforms.specs import SPECS, rendered_text
from app.schemas import ApproveRequest, ChangeRequest, ImproveRequest, ResolveRequest, ScheduleRequest, VariantUpdate
from app.security import current_user, require_brand, require_item, require_variant
from app.workers.tasks import advance_content, enqueue, publish

router = APIRouter(prefix="/api", tags=["content"])


def variants_json(db: Session, variants: list[ContentVariant]) -> list[dict]:
    ids = [v.id for v in variants]
    schedules = {s.variant_id: s for s in db.scalars(select(Schedule).where(Schedule.variant_id.in_(ids)))}
    posts = {p.variant_id: p for p in db.scalars(select(Publication).where(Publication.variant_id.in_(ids)))}
    brands = {v.brand_id for v in variants}
    accounts = {
        (c.brand_id, c.platform): c
        for c in db.scalars(select(PlatformConnection).where(PlatformConnection.brand_id.in_(brands)))
    }
    approvals = {
        a.variant_id: (a, name or email)
        for a, name, email in db.execute(
            select(Approval, User.name, User.email)
            .join(User, User.id == Approval.approved_by)
            .where(Approval.variant_id.in_(ids), Approval.revoked_at.is_(None))
            .order_by(Approval.created_at)
        )
    }
    result = []
    for v in variants:
        s, p, (a, approver) = schedules.get(v.id), posts.get(v.id), approvals.get(v.id, (None, ""))
        account = accounts.get((v.brand_id, v.platform))
        result.append(
            {
                "id": v.id,
                # The real account this would be posted to, or null when posting is simulated.
                "real_account": account.handle if account and account.adapter != "mock" else None,
                "item_id": v.item_id,
                "platform": v.platform,
                "status": v.status,
                "content": v.content,
                "content_hash": v.content_hash,
                "preview": rendered_text(v.platform, v.content),
                "media": v.media,
                "qa": v.qa,
                "blocking": blocking(v.qa) + review.media_problems(v),
                "time_suggestions": v.time_suggestions,
                "publish_at": s.publish_at if s else None,
                "approval": {"by": approver, "at": a.created_at} if a else None,
                "publication": {
                    "status": p.status,
                    "published_at": p.published_at,
                    "url": p.url,
                    "simulated": p.simulated,
                    "error": p.error,
                }
                if p
                else None,
            }
        )
    return result


def item_summary(item: ContentItem) -> dict:
    return {
        "id": item.id,
        "brand_id": item.brand_id,
        "campaign_id": item.campaign_id,
        "title": item.title,
        "angle": item.angle,
        "pillar": item.pillar,
        "status": item.status,
        "utility": item.utility,
        "error": item.error,
        "platforms": item.platforms,
        "variants": [{"id": v.id, "platform": v.platform, "status": v.status} for v in item.variants],
    }


def _variant_response(db: Session, variant_id: uuid.UUID) -> dict:
    db.expire_all()
    return variants_json(db, [db.get(ContentVariant, variant_id)])[0]


@router.get("/brands/{brand_id}/review")
def review_queue(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    items = db.scalars(
        select(ContentItem)
        .where(
            ContentItem.brand_id == brand_id,
            ContentItem.variants.any(ContentVariant.status == VariantStatus.IN_REVIEW),
        )
        .options(selectinload(ContentItem.variants))
        .order_by(ContentItem.created_at, ContentItem.position)
    ).all()
    return [item_summary(i) for i in items]


@router.get("/content/{item_id}")
def get_item(item_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = require_item(db, user, item_id)
    ids = [v.id for v in item.variants]
    history = db.execute(
        select(AuditLog, User.name, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(AuditLog.variant_id.in_(ids))
        .order_by(AuditLog.created_at.desc())
        .limit(50)
    ).all()
    platform = {v.id: v.platform for v in item.variants}
    research = research_context(db, item.campaign_id)
    has_sources = any(f["sources"] for f in research)
    variants = variants_json(db, item.variants)
    teaching = {v.id for _, v in style.new_edits(db, item.brand_id)}
    for v in variants:
        v["teaches_style"] = v["id"] in teaching
        v["visibility"] = score_post(v["platform"], v["content"], item.keywords, item.brand.name, has_sources)
    return {
        **item_summary(item),
        "campaign_goal": item.campaign.goal,
        "master": item.master,
        "optimization": item.optimization,
        "review_notes": item.review_notes,
        "research": research,
        "variants": variants,
        "history": [
            {
                "action": a.action,
                "platform": platform[a.variant_id],
                "by": name or email or "System",
                "at": a.created_at,
            }
            for a, name, email in history
        ],
    }


@router.post("/content/{item_id}/request-changes")
def request_changes(
    item_id: uuid.UUID,
    body: ChangeRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    item = require_item(db, user, item_id, Role.APPROVER, lock=True)
    review.request_changes(db, user, item, body.notes)
    db.commit()
    enqueue(advance_content, item_id)
    return {"ok": True}


@router.post("/content/{item_id}/retry")
def retry_item(item_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = require_item(db, user, item_id, Role.EDITOR, lock=True)
    if item.status != ItemStatus.FAILED:
        raise HTTPException(409, "This post has not failed")
    item.status, item.error = ItemStatus.QUEUED, ""
    db.commit()
    enqueue(advance_content, item_id)
    return {"ok": True}


@router.put("/variants/{variant_id}")
def edit_variant(
    variant_id: uuid.UUID,
    body: VariantUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    variant = require_variant(db, user, variant_id, Role.EDITOR, lock=True)
    review.edit(db, user, variant, body.content, body.media, body.content_hash)
    db.commit()
    return _variant_response(db, variant_id)


@router.post("/variants/{variant_id}/improve")
def improve_field(
    variant_id: uuid.UUID,
    body: ImproveRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """A suggestion for the editor. Nothing is saved, so an approval stays as it is until the person saves."""
    v = require_variant(db, user, variant_id, Role.EDITOR)
    if body.field not in {f.key for f in SPECS[v.platform].fields}:
        raise HTTPException(422, f"{SPECS[v.platform].label} posts do not have this part")
    draft = review.clean_content(v.platform, body.content)
    brand, research = brand_context(db, v.brand), research_context(db, v.item.campaign_id)
    platform, media, ids = v.platform, v.media, (v.brand_id, v.item.campaign_id, v.item_id)
    db.rollback()  # do not hold a connection while waiting for the model
    try:
        with agent_run("improve", *ids, quick=True) as llm:
            value = improve.run(llm, brand, platform, body.field, draft, body.wish, research)
    except LLMError as exc:
        raise HTTPException(502, explain(exc, brand["timezone"])) from exc
    if not value:
        raise HTTPException(502, "The suggestion came back empty. Try again.")
    after = check_rules(platform, draft | {body.field: value}, media, brand["banned_words"])
    return {"value": value, "problems": blocking({"issues": after})}


@router.post("/variants/{variant_id}/approve")
def approve_variant(
    variant_id: uuid.UUID,
    body: ApproveRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    variant = require_variant(db, user, variant_id, Role.APPROVER, lock=True)
    wake = review.approve(db, user, variant, body.content_hash)
    db.commit()
    if wake:
        enqueue(advance_content, variant.item_id)
    return _variant_response(db, variant_id)


@router.post("/variants/{variant_id}/reject")
def reject_variant(variant_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    variant = require_variant(db, user, variant_id, Role.APPROVER, lock=True)
    wake = review.reject(db, user, variant)
    db.commit()
    if wake:
        enqueue(advance_content, variant.item_id)
    return _variant_response(db, variant_id)


@router.get("/variants/{variant_id}/suggestions")
def time_suggestions(variant_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return suggestions_for(db, require_variant(db, user, variant_id), datetime.now(UTC))


@router.put("/variants/{variant_id}/schedule")
def schedule_variant(
    variant_id: uuid.UUID,
    body: ScheduleRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    variant = require_variant(db, user, variant_id, Role.APPROVER, lock=True)
    review.schedule(db, user, variant, body.local_time, body.publish_now)
    db.commit()
    if body.publish_now:
        enqueue(publish, variant_id)
    return _variant_response(db, variant_id)


@router.delete("/variants/{variant_id}/schedule")
def cancel_schedule(variant_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    variant = require_variant(db, user, variant_id, Role.APPROVER, lock=True)
    review.unschedule(db, user, variant)
    db.commit()
    return _variant_response(db, variant_id)


@router.post("/variants/{variant_id}/resolve")
def resolve_variant(
    variant_id: uuid.UUID,
    body: ResolveRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    variant = require_variant(db, user, variant_id, Role.APPROVER, lock=True)
    review.resolve(db, user, variant, body.outcome, body.url)
    db.commit()
    return _variant_response(db, variant_id)


@router.get("/brands/{brand_id}/calendar")
def calendar(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    shown = [s for s in VariantStatus if s not in ("draft", "in_review", "rejected")]
    variants = db.scalars(
        select(ContentVariant)
        .where(ContentVariant.brand_id == brand_id, ContentVariant.status.in_(shown))
        .options(selectinload(ContentVariant.item))
        .order_by(ContentVariant.updated_at.desc())
        .limit(500)
    ).all()
    titles = {v.id: v.item.title for v in variants}
    return [{**v, "title": titles[v["id"]]} for v in variants_json(db, list(variants))]
