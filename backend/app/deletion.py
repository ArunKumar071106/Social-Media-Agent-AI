"""Deleting data for good. docs/privacy-policy.md describes this, so keep the two in step."""

import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import Text, delete, exists, literal, or_, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, aliased

from app import audit
from app.connections import change_account
from app.db import transaction
from app.models import (
    Approval,
    AuditLog,
    Brand,
    Insight,
    LearnedWeight,
    MediaAsset,
    Membership,
    Metric,
    OAuthGrant,
    Organization,
    PlatformConnection,
    Publication,
    Role,
    Schedule,
    User,
    VariantStatus,
    now,
)
from app.storage import get_storage

GRANTS_LIVE = timedelta(minutes=15)
RESULTS_LIVE = timedelta(days=365)  # LinkedIn's limit for Page reporting data


def _not_while_publishing(db: Session, brand_ids: list[uuid.UUID]) -> None:
    """Locks the connections first, in the same order as publishing, so nothing can start meanwhile."""
    db.scalars(
        select(PlatformConnection.id)
        .where(PlatformConnection.brand_id.in_(brand_ids))
        .order_by(PlatformConnection.id)
        .with_for_update()
    ).all()
    busy = select(Publication.id).where(
        Publication.brand_id.in_(brand_ids), Publication.status == VariantStatus.PUBLISHING
    )
    if db.scalar(busy.limit(1)):
        raise HTTPException(409, "A post is being published right now. Try again in a minute.")


def _delete_agent_memory(db: Session) -> None:
    """LangGraph keeps its own copy of drafts. Remove every copy whose post or campaign is gone."""
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        db.execute(
            text(
                f"DELETE FROM {table} t WHERE"
                " NOT EXISTS (SELECT 1 FROM content_items i WHERE i.thread_id = t.thread_id)"
                " AND NOT EXISTS (SELECT 1 FROM campaigns c WHERE 'campaign-' || c.id::text = t.thread_id)"
            )
        )


def delete_linkedin_data(db: Session, user: User, brand_id: uuid.UUID) -> int:
    """Disconnects and forgets everything LinkedIn told us. Returns how many approvals were withdrawn."""
    _not_while_publishing(db, [brand_id])
    withdrawn = change_account(db, user, brand_id, "linkedin")
    db.get(Brand, brand_id, with_for_update=True)  # waits for a learning run, see update_learning
    ours = (Publication.brand_id == brand_id, Publication.adapter == "linkedin")
    db.execute(update(Publication).where(*ours).values(external_id="", url="", account_id=""))
    db.execute(update(Publication).where(*ours, Publication.status != VariantStatus.NEEDS_ATTENTION).values(error=""))
    db.execute(delete(Metric).where(Metric.publication_id.in_(select(Publication.id).where(*ours))))
    # Only LinkedIn gives real results today, so everything learned from real results came from it.
    for table in (Insight, LearnedWeight):
        db.execute(delete(table).where(table.brand_id == brand_id, table.simulated.is_(False)))
    db.execute(delete(OAuthGrant).where(OAuthGrant.brand_id == brand_id))
    db.flush()
    db.execute(
        update(AuditLog)
        .where(AuditLog.brand_id == brand_id, AuditLog.detail.has_key("account"))
        .values(detail=AuditLog.detail.op("-", return_type=JSONB)(literal("account", Text)))
        .execution_options(synchronize_session=False)
    )
    audit.record(db, "linkedin_data_deleted", brand_id=brand_id, user_id=user.id)
    return withdrawn


def delete_client(db: Session, user: User, org_id: uuid.UUID) -> None:
    """Deletes a client with its brands, posts, files and history, and members who belong nowhere else."""
    db.get(Organization, org_id, with_for_update=True)
    brand_ids = list(db.scalars(select(Brand.id).where(Brand.organization_id == org_id)))
    _not_while_publishing(db, brand_ids)
    members = db.scalars(
        select(Membership.user_id).where(Membership.organization_id == org_id, Membership.user_id != user.id)
    ).all()
    # Files first: if storage fails, everything else is still there and the person can try again.
    storage = get_storage()
    for key in db.scalars(select(MediaAsset.storage_key).where(MediaAsset.brand_id.in_(brand_ids))):
        storage.delete(key)
    db.execute(delete(Organization).where(Organization.id == org_id))
    _delete_agent_memory(db)
    for member_id in members:
        if not db.scalar(select(Membership.id).where(Membership.user_id == member_id).limit(1)):
            _erase(db, member_id)


def delete_account(db: Session, user: User) -> None:
    owned = select(Membership.organization_id).where(Membership.user_id == user.id, Membership.role == Role.OWNER)
    organizations = db.scalars(
        select(Organization).where(Organization.id.in_(owned)).order_by(Organization.id).with_for_update()
    ).all()
    alone = [
        o.name
        for o in organizations
        if not db.scalar(
            select(Membership.id)
            .where(Membership.organization_id == o.id, Membership.role == Role.OWNER, Membership.user_id != user.id)
            .limit(1)
        )
    ]
    if alone:
        raise HTTPException(
            409, f"You are the only owner of {', '.join(alone)}. Add another owner or delete that client first."
        )
    # Access this person gave through their own LinkedIn sign-in ends with their account.
    theirs = select(PlatformConnection).where(PlatformConnection.connected_by == user.id)
    for connection in db.scalars(theirs.order_by(PlatformConnection.id)).all():
        change_account(db, user, connection.brand_id, connection.platform)
    db.flush()
    _erase(db, user.id)


def _erase(db: Session, user_id: uuid.UUID) -> None:
    db.execute(delete(Membership).where(Membership.user_id == user_id))
    db.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user_id))
    db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    kept = or_(exists().where(Approval.approved_by == user_id), exists().where(Schedule.scheduled_by == user_id))
    if db.scalar(select(kept)):
        # Their approvals must stay valid and on record, so keep the row but nothing that identifies them.
        db.execute(
            update(User)
            .where(User.id == user_id)
            .values(email=f"deleted-{user_id}@deleted.invalid", name="Deleted person", deleted_at=now())
        )
    else:
        db.execute(delete(User).where(User.id == user_id).execution_options(synchronize_session=False))


def clean_up() -> None:
    """Runs every hour. Removes what has reached the end of its time."""
    with transaction() as db:
        db.execute(delete(OAuthGrant).where(OAuthGrant.created_at < now() - GRANTS_LIVE))
        db.execute(delete(Metric).where(Metric.collected_at < now() - RESULTS_LIVE))
        real = aliased(Publication)
        for table in (Insight, LearnedWeight):
            has_results = exists().where(
                real.brand_id == table.brand_id, Metric.publication_id == real.id, Metric.simulated.is_(False)
            )
            db.execute(
                delete(table)
                .where(table.simulated.is_(False), ~has_results)
                .execution_options(synchronize_session=False)
            )
        _delete_agent_memory(db)


def confirm(typed: str, expected: str) -> None:
    if typed.strip().casefold() != expected.strip().casefold():
        raise HTTPException(422, f"Type {expected} exactly to confirm")
