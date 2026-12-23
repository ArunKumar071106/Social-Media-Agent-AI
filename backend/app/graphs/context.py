"""What the agents get to know about a brand: the 'model' in model-based agent."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Brand, ContentItem, Insight, ResearchFinding


def brand_context(db: Session, brand: Brand, exclude_campaign: uuid.UUID | None = None) -> dict:
    p = brand.profile
    recent = select(ContentItem.title).where(ContentItem.brand_id == brand.id)
    if exclude_campaign:
        recent = recent.where(ContentItem.campaign_id != exclude_campaign)
    insights = select(Insight).where(Insight.brand_id == brand.id).order_by(Insight.created_at.desc()).limit(5)
    return {
        "name": brand.name,
        "timezone": brand.timezone,
        "description": p.description,
        "industry": p.industry,
        "audience": p.audience,
        "tone": p.tone,
        "website": p.website,
        "topics": p.topics,
        "competitors": p.competitors,
        "banned_words": p.banned_words,
        "recent_content": list(db.scalars(recent.order_by(ContentItem.created_at.desc()).limit(30))),
        # Simulated results are kept away from the writing agents; they are not real evidence.
        "performance_insights": [f"{i.title}. {i.body}" for i in db.scalars(insights) if not i.simulated],
    }


def research_context(db: Session, campaign_id: uuid.UUID) -> list[dict]:
    rows = db.scalars(select(ResearchFinding).where(ResearchFinding.campaign_id == campaign_id))
    return [{"kind": f.kind, "title": f.title, "summary": f.summary, "sources": f.sources} for f in rows]
