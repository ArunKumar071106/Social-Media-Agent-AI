"""Connecting and disconnecting real accounts.

A change of account withdraws every approval for that platform. Otherwise a post approved while posting was
simulated would go out for real.
"""

import logging
import uuid
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.crypto import decrypt, encrypt
from app.db import transaction
from app.models import ContentVariant, PlatformConnection, User, VariantStatus, now
from app.platforms import linkedin
from app.review import void_approval

log = logging.getLogger(__name__)
V = VariantStatus
REFRESH_BEFORE = timedelta(days=10)


def change_account(
    db: Session,
    user: User,
    brand_id: uuid.UUID,
    platform: str,
    *,
    adapter: str = "mock",
    account_id: str = "",
    handle: str = "",
    tokens: str = "",
    token_expires_at: datetime | None = None,
) -> int:
    """Returns how many approved posts went back to review."""
    connection = db.scalar(
        select(PlatformConnection)
        .where(PlatformConnection.brand_id == brand_id, PlatformConnection.platform == platform)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if connection is None:
        connection = PlatformConnection(brand_id=brand_id, platform=platform, adapter="mock", account_id="")
        db.add(connection)
    changed = (connection.adapter, connection.account_id) != (adapter, account_id)
    withdrawn = 0
    if changed:
        # Lock every version that is not final, so an approval in progress is seen too.
        variants = db.scalars(
            select(ContentVariant)
            .where(
                ContentVariant.brand_id == brand_id,
                ContentVariant.platform == platform,
                ContentVariant.status != V.PUBLISHED,
            )
            .order_by(ContentVariant.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        if any(v.status == V.PUBLISHING for v in variants):
            raise HTTPException(409, "A post is being published right now. Try again in a minute.")
        for v in variants:
            if v.status in (V.APPROVED, V.SCHEDULED, V.FAILED):
                void_approval(db, v, V.IN_REVIEW, "account changed")
                audit.record(db, "approval_withdrawn", brand_id=brand_id, variant_id=v.id, user_id=user.id)
                withdrawn += 1
    connection.adapter, connection.account_id, connection.handle = adapter, account_id, handle
    connection.tokens, connection.token_expires_at = tokens, token_expires_at
    real = adapter != "mock"
    connection.connected_by, connection.connected_at = (user.id, now()) if real else (None, None)
    db.flush()
    if changed:
        # Recompute fingerprints, so nobody can approve a page they opened before the change.
        for v in variants:
            if v.status != V.NEEDS_ATTENTION:
                v.updated_at = now()
    audit.record(
        db,
        "account_connected" if real else "account_disconnected",
        brand_id=brand_id,
        user_id=user.id,
        platform=platform,
        account=account_id,
    )
    return withdrawn


def token_values(response: dict) -> tuple[str, datetime]:
    tokens = {k: response[k] for k in ("access_token", "refresh_token") if response.get(k)}
    return encrypt(tokens), now() + timedelta(seconds=int(response["expires_in"]))


def refresh_expiring() -> None:
    """Renews LinkedIn access where LinkedIn gave us a refresh token. Otherwise a person reconnects."""
    due = select(PlatformConnection.id).where(
        PlatformConnection.adapter == "linkedin", PlatformConnection.token_expires_at < now() + REFRESH_BEFORE
    )
    with transaction() as db:
        ids = db.scalars(due).all()
    for connection_id in ids:
        with transaction() as db:
            connection = db.get(PlatformConnection, connection_id, with_for_update=True)
            old = decrypt(connection.tokens) if connection.tokens else {}
            if "refresh_token" not in old:
                continue
            try:
                new = linkedin.get_tokens(grant_type="refresh_token", refresh_token=old["refresh_token"])
                connection.tokens, connection.token_expires_at = token_values({**old, **new})
            except Exception as exc:
                log.warning("Could not renew LinkedIn access for connection %s: %s", connection_id, exc)
