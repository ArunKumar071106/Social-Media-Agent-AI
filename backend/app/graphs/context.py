"""What the agents get to know about a brand: the 'model' in model-based agent.

Platform results are left out on purpose. Simulated ones are not evidence, and LinkedIn's data terms may not
allow sending real ones to an AI provider. Results still shape plans through the learned weights, in Python.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.style import active_rules
from app.models import Brand, ContentItem, ResearchFinding


def brand_context(db: Session, brand: Brand, exclude_campaign: uuid.UUID | None = None) -> dict:
    p = brand.profile
    recent = select(ContentItem.title).where(ContentItem.brand_id == brand.id)
    if exclude_campaign:
        recent = recent.where(ContentItem.campaign_id != exclude_campaign)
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
        "style_rules": active_rules(db, brand.id),
        "recent_content": list(db.scalars(recent.order_by(ContentItem.created_at.desc()).limit(30))),
    }


def research_context(db: Session, campaign_id: uuid.UUID) -> list[dict]:
    rows = db.scalars(select(ResearchFinding).where(ResearchFinding.campaign_id == campaign_id))
    return [{"kind": f.kind, "title": f.title, "summary": f.summary, "sources": f.sources} for f in rows]
