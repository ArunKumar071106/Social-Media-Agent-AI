"""Everything a person can decide about a post. Callers pass rows already locked by `require_variant`."""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.agents.quality import blocking, check_rules, report
from app.models import (
    Approval,
    ContentItem,
    ContentVariant,
    ItemStatus,
    MediaAsset,
    Publication,
    Schedule,
    User,
    VariantStatus,
    now,
)
from app.platforms.specs import SPECS
from app.publishing.service import valid_approval
from app.schemas import MediaUse

V = VariantStatus
EDITABLE = {V.IN_REVIEW, V.APPROVED, V.SCHEDULED, V.REJECTED, V.FAILED}
WRITING = {ItemStatus.QUEUED, ItemStatus.GENERATING, ItemStatus.FAILED}


def _refuse(message: str) -> HTTPException:
    return HTTPException(409, message)


def _who(variant: ContentVariant, user: User) -> dict:
    return {"brand_id": variant.brand_id, "variant_id": variant.id, "user_id": user.id}


def void_approval(db: Session, variant: ContentVariant, new_status: V, reason: str) -> None:
    """Withdraws approval and any schedule. The variant leaves the approved states first."""
    variant.status = new_status
    variant.time_suggestions = []
    db.flush()
    if schedule := db.get(Schedule, variant.id):
        db.delete(schedule)
    for approval in db.scalars(
        select(Approval).where(Approval.variant_id == variant.id, Approval.revoked_at.is_(None))
    ):
        approval.revoked_at, approval.revoked_reason = now(), reason


def _settle(db: Session, item: ContentItem) -> bool:
    """When nothing is left to review, hand the outcome to the paused graph. True: wake it up."""
    db.flush()
    statuses = set(db.scalars(select(ContentVariant.status).where(ContentVariant.item_id == item.id)))
    if item.status != ItemStatus.IN_REVIEW or V.IN_REVIEW in statuses:
        return False
    item.pending_decision = {"action": "rejected" if statuses == {V.REJECTED} else "approved"}
    item.status = ItemStatus.FINALIZING
    return True


def _media(db: Session, variant: ContentVariant, uses: list[MediaUse]) -> list[dict]:
    result = []
    for use in {u.id: u for u in uses}.values():
        asset = db.get(MediaAsset, use.id)
        if asset is None or asset.brand_id != variant.brand_id:
            raise HTTPException(422, "That media file does not belong to this brand")
        # The checksum is part of what gets approved, not just the file's id.
        entry = {
            "id": str(asset.id),
            "sha256": asset.sha256,
            "content_type": asset.content_type,
            "filename": asset.filename,
        }
        # Added only when set, so posts from before these existed keep their fingerprint and approval.
        if use.alt and asset.content_type.startswith("image/"):
            entry["alt"] = use.alt
        if asset.ai_generated:
            entry["ai"] = True
        result.append(entry)
    return result


def clean_content(platform: str, content: dict) -> dict:
    result = {}
    for f in SPECS[platform].fields:
        value = content.get(f.key, [] if f.kind == "list" else "")
        if isinstance(value, list) != (f.kind == "list"):
            raise HTTPException(422, f"{f.label} has the wrong type")
        result[f.key] = [t.strip().lstrip("#") for t in value if t.strip("# ")] if f.kind == "list" else value
    if sum(len(str(v)) for v in result.values()) > 200_000:
        raise HTTPException(422, "This post is too long")
    return result


def edit(db: Session, user: User, variant: ContentVariant, content: dict, uses: list[MediaUse], seen: str) -> None:
    item = variant.item
    if item.status in WRITING or variant.status not in EDITABLE:
        raise _refuse(f"This post cannot be edited while it is {variant.status.replace('_', ' ')}")
    if seen != variant.content_hash:
        raise _refuse("Someone changed this post since you opened it. Reload to see the latest version.")
    content, media = clean_content(variant.platform, content), _media(db, variant, uses)
    if content == variant.content and media == variant.media:
        return
    void_approval(db, variant, V.IN_REVIEW, "edited")
    variant.content, variant.media = content, media
    # Only the rules run again here, so say that the facts in this version were not checked.
    rules = check_rules(variant.platform, content, media, variant.brand.profile.banned_words)
    variant.qa = {**report(rules), "edited": True}
    if item.status == ItemStatus.REJECTED:
        item.status = ItemStatus.COMPLETED
    audit.record(db, "edited", **_who(variant, user))


def media_problems(variant: ContentVariant) -> list[str]:
    if variant.platform != "linkedin":
        return []
    unsupported = [m["filename"] for m in variant.media if m["content_type"] not in ("image/jpeg", "image/png")]
    return (
        [f"LinkedIn posts can only use JPEG or PNG images for now: {', '.join(unsupported)}"] if unsupported else []
    )


def approve(db: Session, user: User, variant: ContentVariant, seen: str) -> bool:
    if variant.item.status in WRITING or variant.status != V.IN_REVIEW:
        raise _refuse("This post is not waiting for review")
    if seen != variant.content_hash:
        raise _refuse("This post changed since you opened it. Reload and review the latest version.")
    if problems := blocking(variant.qa) + media_problems(variant):
        raise _refuse("Fix this before approving: " + "; ".join(problems))
    db.add(Approval(variant_id=variant.id, approved_by=user.id, content_hash=variant.content_hash))
    db.flush()
    variant.status = V.APPROVED
    audit.record(db, "approved", **_who(variant, user), content_hash=variant.content_hash)
    return _settle(db, variant.item)


def reject(db: Session, user: User, variant: ContentVariant) -> bool:
    if variant.item.status in WRITING or variant.status not in EDITABLE:
        raise _refuse("This post can no longer be rejected")
    void_approval(db, variant, V.REJECTED, "rejected")
    audit.record(db, "rejected", **_who(variant, user))
    return _settle(db, variant.item)


def request_changes(db: Session, user: User, item: ContentItem, notes: str) -> None:
    """Sends the whole post back to the Creation Agent. Withdraws every approval on it."""
    if item.status not in (ItemStatus.IN_REVIEW, ItemStatus.COMPLETED, ItemStatus.REJECTED):
        raise _refuse("The agents are still working on this post")
    variants = db.scalars(
        select(ContentVariant)
        .where(ContentVariant.item_id == item.id)
        .order_by(ContentVariant.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if any(v.status not in EDITABLE for v in variants):
        raise _refuse("Part of this post is already published. Edit the remaining versions instead.")
    for v in variants:
        void_approval(db, v, V.DRAFT, "changes requested")
        audit.record(db, "changes_requested", **_who(v, user), notes=notes)
    item.review_notes = notes
    if item.status == ItemStatus.IN_REVIEW:
        item.pending_decision = {"action": "changes", "notes": notes}
    else:  # the earlier run has ended, so start a new one
        item.thread_id = str(uuid.uuid4())
        item.pending_decision = None
    item.status = ItemStatus.QUEUED


def to_utc(local: datetime, timezone: str) -> datetime:
    if local.tzinfo:
        raise HTTPException(422, "Send the time in the brand's timezone, without an offset")
    tz = ZoneInfo(timezone)
    result = local.replace(tzinfo=tz).astimezone(UTC)
    if result.astimezone(tz).replace(tzinfo=None) != local:
        raise HTTPException(422, "That time is skipped by a clock change. Pick another one.")
    return result


def schedule(
    db: Session, user: User, variant: ContentVariant, local_time: datetime | None, publish_now: bool
) -> None:
    if variant.status not in (V.APPROVED, V.SCHEDULED, V.FAILED):
        raise _refuse("Only an approved post can be scheduled")
    if valid_approval(db, variant) is None:
        raise _refuse("This post needs approval first")
    if publish_now == (local_time is not None):
        raise HTTPException(422, "Choose a time, or publish now")
    when = now() if publish_now else to_utc(local_time, variant.brand.timezone)
    if when < now() - timedelta(minutes=1):
        raise HTTPException(422, "Choose a time in the future")
    if when > now() + timedelta(days=366):
        raise HTTPException(422, "Choose a time within the next year")
    row = db.get(Schedule, variant.id)
    if row:
        row.publish_at, row.scheduled_by = when, user.id
    else:
        db.add(Schedule(variant_id=variant.id, publish_at=when, scheduled_by=user.id))
    variant.status = V.SCHEDULED
    audit.record(db, "scheduled", **_who(variant, user), publish_at=when.isoformat())


def unschedule(db: Session, user: User, variant: ContentVariant) -> None:
    if variant.status != V.SCHEDULED:
        raise _refuse("This post is not scheduled")
    if row := db.get(Schedule, variant.id):
        db.delete(row)
    variant.status = V.APPROVED
    audit.record(db, "unscheduled", **_who(variant, user))


def resolve(db: Session, user: User, variant: ContentVariant, outcome: str, url: str) -> None:
    """A person checked the platform after an unclear publishing attempt."""
    if variant.status != V.NEEDS_ATTENTION:
        raise _refuse("This post does not need attention")
    if url and not url.startswith(("https://", "http://")):
        raise HTTPException(422, "Enter a full link that starts with https://")
    publication = db.scalar(select(Publication).where(Publication.variant_id == variant.id))
    if outcome == "published":
        publication.status = variant.status = V.PUBLISHED
        publication.published_at, publication.url = publication.started_at, url
    else:
        publication.status = V.FAILED
        # The account may have changed since the attempt. Only an approval for today's account still counts.
        variant.status = V.IN_REVIEW
        db.flush()
        db.refresh(variant)
        if valid_approval(db, variant):
            variant.status = V.APPROVED
    audit.record(db, "resolved", **_who(variant, user), outcome=outcome)
