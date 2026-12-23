"""Loads what the Scheduling Agent needs from the database."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.analytics import learned_weights
from app.agents.scheduling import suggest
from app.models import ContentVariant, Schedule


def suggestions_for(db: Session, variant: ContentVariant, now: datetime) -> list[dict]:
    taken = db.scalars(
        select(Schedule.publish_at)
        .join(ContentVariant)
        .where(
            ContentVariant.brand_id == variant.brand_id,
            ContentVariant.platform == variant.platform,
            ContentVariant.id != variant.id,
        )
    ).all()
    return suggest(
        variant.platform,
        variant.brand.timezone,
        now,
        variant.item.campaign.timing_hints,
        learned_weights(db, variant.brand_id, "time_slot"),
        list(taken),
    )
