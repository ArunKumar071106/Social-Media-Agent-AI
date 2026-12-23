"""Publishing Agent (rules only, no AI). The single place where anything leaves the system.

The order matters. The attempt is committed before the platform is called, so a crash can never lead to
a second post: a variant left in `publishing` goes to a person instead of being retried.
"""

import hashlib
import logging
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.crypto import decrypt
from app.db import transaction
from app.models import (
    Approval,
    ContentVariant,
    MediaAsset,
    Metric,
    PlatformConnection,
    Publication,
    Schedule,
    VariantStatus,
    now,
)
from app.platforms.base import Account, Post, PublishRejected
from app.platforms.registry import get_adapter
from app.platforms.specs import rendered_text
from app.storage import get_storage

log = logging.getLogger(__name__)
# A post this late (for example after an outage) goes back to a person instead of out.
TOO_LATE = timedelta(hours=6)
STUCK_AFTER = timedelta(minutes=10)


def valid_approval(db: Session, variant: ContentVariant) -> Approval | None:
    return db.scalar(
        select(Approval)
        .where(
            Approval.variant_id == variant.id,
            Approval.content_hash == variant.content_hash,
            Approval.revoked_at.is_(None),
        )
        .order_by(Approval.created_at.desc())
        .limit(1)
    )


def publish_variant(variant_id: uuid.UUID) -> str:
    """Publishes a due, approved variant. Returns what happened."""
    claimed = _claim(variant_id)
    if isinstance(claimed, str):
        return claimed
    post, adapter_name = claimed
    try:
        adapter = get_adapter(adapter_name)
        with transaction() as db:
            account = account_for(db, post.key)
        result = adapter.publish(post, account)
    except PublishRejected as exc:
        return _finish(variant_id, VariantStatus.FAILED, error=str(exc))
    except Exception as exc:
        log.exception("Unknown publishing outcome for variant %s", variant_id)
        return _finish(
            variant_id,
            VariantStatus.NEEDS_ATTENTION,
            error=f"We could not confirm whether this was posted: {exc}"[:2000],
        )
    return _finish(
        variant_id,
        VariantStatus.PUBLISHED,
        external_id=result.external_id,
        url=result.url,
        simulated=adapter.simulated,
        published_at=now(),
    )


def _claim(variant_id: uuid.UUID) -> tuple[Post, str] | str:
    with transaction() as db:
        unlocked = db.get(ContentVariant, variant_id)
        if unlocked is None:
            return "skipped"
        # Hold the connection still first, in the same order as app/connections.py.
        connection = db.scalar(
            select(PlatformConnection)
            .where(PlatformConnection.brand_id == unlocked.brand_id, PlatformConnection.platform == unlocked.platform)
            .with_for_update(read=True)
        )
        variant = db.get(ContentVariant, variant_id, with_for_update=True, populate_existing=True)
        if variant is None or variant.status != VariantStatus.SCHEDULED:
            return "skipped"
        schedule = db.get(Schedule, variant_id)
        if schedule is None or schedule.publish_at > now():
            return "not_due"
        who = {"brand_id": variant.brand_id, "variant_id": variant.id}
        approval = valid_approval(db, variant)
        if approval is None:
            db.delete(schedule)
            variant.status = VariantStatus.IN_REVIEW
            audit.record(db, "publish_blocked", **who, reason="no valid approval")
            return "blocked"
        if now() - schedule.publish_at > TOO_LATE:
            audit.record(db, "publish_missed", **who, publish_at=schedule.publish_at.isoformat())
            db.delete(schedule)
            variant.status = VariantStatus.APPROVED
            return "missed"

        publication = db.scalar(select(Publication).where(Publication.variant_id == variant_id))
        if publication is None:
            publication = Publication(
                id=uuid.uuid4(), variant_id=variant_id, brand_id=variant.brand_id, platform=variant.platform
            )
            db.add(publication)
        elif publication.status == VariantStatus.FAILED:
            publication.attempts += 1
            publication.error = ""
        else:
            return "skipped"
        publication.status, publication.started_at = VariantStatus.PUBLISHING, now()
        variant.status = VariantStatus.PUBLISHING
        db.delete(schedule)
        audit.record(db, "publishing", **who, approval_id=str(approval.id))
        publication.adapter = connection.adapter if connection else "none"
        publication.account_id = connection.account_id if connection else ""
        post = Post(
            key=publication.id,
            platform=variant.platform,
            text=rendered_text(variant.platform, variant.content),
            content=variant.content,
            media=variant.media,
            load=load_media,
        )
        return post, publication.adapter


def account_for(db: Session, publication_id: uuid.UUID) -> Account:
    """The account a publication belongs to, with its token if that account is still connected."""
    publication = db.get(Publication, publication_id)
    if publication.adapter == "mock":
        return Account()
    connection = db.scalar(
        select(PlatformConnection).where(
            PlatformConnection.brand_id == publication.brand_id,
            PlatformConnection.platform == publication.platform,
            PlatformConnection.adapter == publication.adapter,
            PlatformConnection.account_id == publication.account_id,
        )
    )
    if connection is None or not connection.tokens:
        raise PublishRejected("The account is no longer connected")
    if connection.token_expires_at and connection.token_expires_at <= now():
        raise PublishRejected("Access has expired. An owner needs to reconnect the account on the Brand page.")
    return Account(publication.account_id, decrypt(connection.tokens)["access_token"])


def load_media(media: dict) -> bytes:
    with transaction() as db:
        asset = db.get(MediaAsset, uuid.UUID(media["id"]))
        key = asset.storage_key if asset else None
    data = get_storage().get(key) if key else b""
    if hashlib.sha256(data).hexdigest() != media["sha256"]:
        raise PublishRejected("The media file is not the one that was approved")
    return data


def _finish(variant_id: uuid.UUID, status: VariantStatus, **values) -> str:
    with transaction() as db:
        variant = db.get(ContentVariant, variant_id, with_for_update=True)
        publication = db.scalar(select(Publication).where(Publication.variant_id == variant_id))
        publication.status = variant.status = status
        for key, value in values.items():
            setattr(publication, key, value)
        audit.record(
            db, status.value, brand_id=variant.brand_id, variant_id=variant_id, error=values.get("error", "")
        )
    return status.value


def due_variants(db: Session) -> list[uuid.UUID]:
    return list(db.scalars(select(Schedule.variant_id).where(Schedule.publish_at <= now()).limit(200)))


def flag_stuck() -> int:
    """A worker died mid-publish. Nobody knows if the post went out, so ask a person."""
    with transaction() as db:
        ids = list(
            db.scalars(
                select(Publication.variant_id).where(
                    Publication.status == VariantStatus.PUBLISHING,
                    Publication.started_at < now() - STUCK_AFTER,
                )
            )
        )
    for variant_id in ids:
        _finish(
            variant_id,
            VariantStatus.NEEDS_ATTENTION,
            error="Publishing was interrupted. Check the platform to see whether the post went out.",
        )
    return len(ids)


def collect_metrics(brand_id: uuid.UUID) -> int:
    with transaction() as db:
        publications = db.scalars(
            select(Publication).where(
                Publication.brand_id == brand_id,
                Publication.status == VariantStatus.PUBLISHED,
                Publication.external_id != "",
                Publication.published_at > now() - timedelta(days=90),
            )
        ).all()
    saved = 0
    for p in publications:
        try:
            with transaction() as db:
                account = account_for(db, p.id)
            numbers = get_adapter(p.adapter).metrics(p.platform, p.external_id, p.published_at, account)
        except Exception as exc:
            log.warning("Could not collect metrics for publication %s: %s", p.id, exc)
            continue
        with transaction() as db:
            # The results may have been deleted while we were asking for them. Do not bring them back.
            current = db.scalar(
                select(Publication.external_id).where(Publication.id == p.id).with_for_update(read=True)
            )
            if current != p.external_id:
                continue
            db.add(Metric(publication_id=p.id, simulated=p.simulated, **vars(numbers)))
        saved += 1
    return saved
