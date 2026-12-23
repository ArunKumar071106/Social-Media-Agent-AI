"""Background jobs. Each one is safe to run twice, because queues sometimes deliver twice."""

import logging
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.agents.analytics import update_learning
from app.connections import refresh_expiring
from app.db import transaction
from app.deletion import clean_up
from app.graphs import runner
from app.models import Campaign, CampaignStatus, ContentItem, Publication, VariantStatus, now
from app.publishing import service
from app.workers.celery_app import celery

log = logging.getLogger(__name__)
STALLED_AFTER = timedelta(minutes=10)


def enqueue(task, *args) -> None:
    """Queue a job after a commit. If Redis is down, `recover` or `publish_due` picks the work up later."""
    try:
        task.delay(*(str(a) for a in args))
    except Exception:
        log.exception("Could not queue %s; it will be recovered later", task.name)


@celery.task(bind=True, max_retries=20)
def plan_campaign(self, campaign_id: str):
    try:
        ready = runner.advance_campaign(uuid.UUID(campaign_id))
    except runner.Busy as exc:
        raise self.retry(countdown=5, exc=exc) from exc
    for item_id in ready:
        enqueue(advance_content, item_id)


@celery.task(bind=True, max_retries=20)
def advance_content(self, item_id: str):
    try:
        runner.advance_item(uuid.UUID(item_id))
    except runner.Busy as exc:
        raise self.retry(countdown=3, exc=exc) from exc


@celery.task
def publish_due():
    with transaction() as db:
        due = service.due_variants(db)
    for variant_id in due:
        enqueue(publish, variant_id)


@celery.task
def publish(variant_id: str):
    if service.publish_variant(uuid.UUID(variant_id)) == VariantStatus.PUBLISHED:
        with transaction() as db:
            brand_id = db.scalar(select(Publication.brand_id).where(Publication.variant_id == uuid.UUID(variant_id)))
        enqueue(refresh_metrics, brand_id, "insights")


@celery.task
def refresh_metrics(brand_id: str, insights: str = ""):
    if service.collect_metrics(uuid.UUID(brand_id)):
        update_learning(uuid.UUID(brand_id), write_insights=bool(insights))


def _published_brands() -> list[uuid.UUID]:
    with transaction() as db:
        return list(
            db.scalars(select(Publication.brand_id).where(Publication.status == VariantStatus.PUBLISHED).distinct())
        )


@celery.task
def refresh_all_metrics():
    for brand_id in _published_brands():
        enqueue(refresh_metrics, brand_id)


@celery.task
def refresh_all_insights():
    for brand_id in _published_brands():
        enqueue(refresh_metrics, brand_id, "insights")


@celery.task
def refresh_tokens():
    refresh_expiring()


@celery.task
def remove_expired():
    clean_up()


@celery.task
def recover():
    """Restart work that stalled because a worker or the queue went away."""
    service.flag_stuck()
    cutoff = now() - STALLED_AFTER
    with transaction() as db:
        items = db.scalars(
            select(ContentItem.id).where(ContentItem.status.in_(runner.ACTIVE), ContentItem.updated_at < cutoff)
        ).all()
        campaigns = db.scalars(
            select(Campaign.id).where(
                Campaign.status.in_([CampaignStatus.QUEUED, CampaignStatus.PLANNING]), Campaign.updated_at < cutoff
            )
        ).all()
    for campaign_id in campaigns:
        enqueue(plan_campaign, campaign_id)
    for item_id in items:
        enqueue(advance_content, item_id)
