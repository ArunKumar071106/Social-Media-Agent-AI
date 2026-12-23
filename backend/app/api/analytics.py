import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.analytics import performance, summarize
from app.db import get_db
from app.models import Campaign, ContentVariant, Insight, Role, Schedule, User
from app.security import current_user, require_brand
from app.workers.tasks import enqueue, refresh_metrics

router = APIRouter(prefix="/api/brands/{brand_id}", tags=["analytics"])


@router.get("/analytics")
def analytics(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    posts = performance(db, require_brand(db, user, brand_id))
    insights = db.scalars(select(Insight).where(Insight.brand_id == brand_id).order_by(Insight.created_at))
    return {
        "simulated": bool(posts) and posts[0]["simulated"],
        "totals": {
            "posts": len(posts),
            "impressions": sum(p["impressions"] for p in posts),
            "engagements": sum(p["likes"] + p["comments"] + p["shares"] + p["clicks"] for p in posts),
        },
        "by_platform": summarize(posts, "platform"),
        "by_topic": summarize([p for p in posts if p["pillar"]], "pillar"),
        "posts": sorted(posts, key=lambda p: p["published_at"], reverse=True)[:100],
        "insights": [{"id": i.id, "title": i.title, "body": i.body} for i in insights],
    }


@router.post("/analytics/refresh")
def refresh(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id, Role.EDITOR)
    enqueue(refresh_metrics, brand_id, "insights")
    return {"ok": True}


@router.get("/dashboard")
def dashboard(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    rows = db.execute(
        select(ContentVariant.status, func.count())
        .where(ContentVariant.brand_id == brand_id)
        .group_by(ContentVariant.status)
    )
    counts = {status: count for status, count in rows}
    upcoming = db.scalars(
        select(ContentVariant)
        .join(Schedule, Schedule.variant_id == ContentVariant.id)
        .where(ContentVariant.brand_id == brand_id)
        .order_by(Schedule.publish_at)
        .limit(6)
    ).all()
    times = {v.id: db.get(Schedule, v.id).publish_at for v in upcoming}
    campaigns = db.scalars(
        select(Campaign).where(Campaign.brand_id == brand_id).order_by(Campaign.created_at.desc()).limit(4)
    )
    return {
        "counts": counts,
        "upcoming": [
            {
                "id": v.id,
                "item_id": v.item_id,
                "platform": v.platform,
                "title": v.item.title,
                "publish_at": times[v.id],
            }
            for v in upcoming
        ],
        "campaigns": [{"id": c.id, "goal": c.goal, "status": c.status} for c in campaigns],
    }
