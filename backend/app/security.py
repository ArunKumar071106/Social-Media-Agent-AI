"""Who is calling, and what may they touch.

Every brand-scoped endpoint goes through `require_brand` (or a helper built on it). People who are
not members get 404, so one client cannot even learn that another client's data exists.
"""

import secrets
import uuid

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Brand, Campaign, ContentItem, ContentVariant, Membership, Role, User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def start_session(request: Request, user: User) -> None:
    request.session.clear()
    request.session.update(user_id=str(user.id), csrf=secrets.token_urlsafe(32))


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    user = db.get(User, uuid.UUID(user_id)) if user_id else None
    if user is None or user.deleted_at:
        raise HTTPException(401, "Please sign in")
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "")
        if not secrets.compare_digest(sent.encode(), request.session.get("csrf", "").encode()):
            raise HTTPException(403, "Your session is out of date. Reload the page and try again.")
    return user


def role_in(db: Session, user: User, organization_id: uuid.UUID) -> Role | None:
    role = db.scalar(
        select(Membership.role).where(Membership.user_id == user.id, Membership.organization_id == organization_id)
    )
    return Role(role) if role else None


def require_org(db: Session, user: User, organization_id: uuid.UUID, minimum: Role = Role.VIEWER) -> Role:
    role = role_in(db, user, organization_id)
    if role is None:
        raise HTTPException(404, "Not found")
    if role.rank < minimum.rank:
        raise HTTPException(403, f"This needs the {minimum.value} role; you are {role.value}")
    return role


def require_brand(db: Session, user: User, brand_id: uuid.UUID, minimum: Role = Role.VIEWER) -> Brand:
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise HTTPException(404, "Not found")
    require_org(db, user, brand.organization_id, minimum)
    return brand


def require_campaign(db: Session, user: User, campaign_id: uuid.UUID, minimum: Role = Role.VIEWER) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(404, "Not found")
    require_brand(db, user, campaign.brand_id, minimum)
    return campaign


def require_item(
    db: Session, user: User, item_id: uuid.UUID, minimum: Role = Role.VIEWER, lock: bool = False
) -> ContentItem:
    item = db.get(ContentItem, item_id, with_for_update=lock, populate_existing=lock)
    if item is None:
        raise HTTPException(404, "Not found")
    require_brand(db, user, item.brand_id, minimum)
    return item


def require_variant(
    db: Session, user: User, variant_id: uuid.UUID, minimum: Role = Role.VIEWER, lock: bool = False
) -> ContentVariant:
    """With lock=True, locks the parent item and then the variant. Always lock in that order."""
    variant = db.get(ContentVariant, variant_id)
    if variant is None:
        raise HTTPException(404, "Not found")
    require_item(db, user, variant.item_id, minimum, lock=lock)
    if lock:
        db.refresh(variant, with_for_update=True)
    return variant
