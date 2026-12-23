import logging
import secrets
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connections import change_account, token_values
from app.db import get_db
from app.models import OAuthGrant, PlatformConnection, Role, User, now
from app.platforms import linkedin
from app.security import current_user, require_brand

router = APIRouter(prefix="/api", tags=["connections"])
log = logging.getLogger(__name__)
CHOOSE_WITHIN = timedelta(minutes=15)


class ChoosePage(BaseModel):
    grant_id: uuid.UUID
    account_id: str


def _callback() -> str:
    return f"{get_settings().public_url}/api/linkedin/callback"


def _enabled() -> None:
    if not get_settings().linkedin_enabled:
        raise HTTPException(404, "LinkedIn is not set up on this server")


@router.get("/brands/{brand_id}/connections")
def list_connections(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    rows = db.execute(
        select(PlatformConnection, User.email)
        .outerjoin(User, User.id == PlatformConnection.connected_by)
        .where(PlatformConnection.brand_id == brand_id)
        .order_by(PlatformConnection.platform)
    )
    return [
        {
            "platform": c.platform,
            "real": c.adapter != "mock",
            "account": c.handle,
            "connected_by": email,
            "connected_at": c.connected_at,
            "expires_at": c.token_expires_at,
        }
        for c, email in rows
    ]


@router.get("/brands/{brand_id}/linkedin/connect")
def connect(brand_id: uuid.UUID, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _enabled()
    require_brand(db, user, brand_id, Role.OWNER)
    state = secrets.token_urlsafe(32)
    request.session["linkedin"] = {"state": state, "brand_id": str(brand_id)}
    return RedirectResponse(linkedin.consent_url(_callback(), state))


@router.get("/linkedin/callback")
def callback(
    request: Request,
    state: str = "",
    code: str = "",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    _enabled()
    started = request.session.pop("linkedin", None)
    page = f"{get_settings().public_url}/brand"
    if not started or not secrets.compare_digest(started["state"].encode(), state.encode()):
        return RedirectResponse(f"{page}?linkedin=expired")
    if not code:
        return RedirectResponse(f"{page}?linkedin=declined")
    brand = require_brand(db, user, uuid.UUID(started["brand_id"]), Role.OWNER)
    try:
        response = linkedin.get_tokens(grant_type="authorization_code", code=code, redirect_uri=_callback())
        accounts = linkedin.administered_pages(response["access_token"])
    except Exception as exc:
        log.warning("Connecting LinkedIn failed: %s", exc)
        return RedirectResponse(f"{page}?linkedin=failed")
    if not accounts:
        return RedirectResponse(f"{page}?linkedin=no_pages")
    tokens, expires = token_values(response)
    db.execute(delete(OAuthGrant).where(OAuthGrant.created_at < now() - CHOOSE_WITHIN))
    grant = OAuthGrant(brand_id=brand.id, user_id=user.id, tokens=tokens, token_expires_at=expires, accounts=accounts)
    db.add(grant)
    db.commit()
    return RedirectResponse(f"{page}?grant={grant.id}")


def _grant(db: Session, user: User, brand_id: uuid.UUID, grant_id: uuid.UUID, lock: bool = False) -> OAuthGrant:
    grant = db.get(OAuthGrant, grant_id, with_for_update=lock)
    if (
        grant is None
        or (grant.user_id, grant.brand_id) != (user.id, brand_id)
        or grant.created_at < now() - CHOOSE_WITHIN
    ):
        raise HTTPException(404, "This LinkedIn sign-in has expired. Connect again.")
    return grant


@router.get("/linkedin/grants/{grant_id}")
def pages(grant_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    grant = db.get(OAuthGrant, grant_id)
    if grant is None:
        raise HTTPException(404, "This LinkedIn sign-in has expired. Connect again.")
    brand = require_brand(db, user, grant.brand_id, Role.OWNER)
    _grant(db, user, brand.id, grant_id)
    return {"brand_id": brand.id, "brand": brand.name, "pages": grant.accounts}


@router.post("/brands/{brand_id}/linkedin")
def choose_page(
    brand_id: uuid.UUID, body: ChoosePage, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    _enabled()
    require_brand(db, user, brand_id, Role.OWNER)
    grant = _grant(db, user, brand_id, body.grant_id, lock=True)
    account = next((a for a in grant.accounts if a["id"] == body.account_id), None)
    if account is None:
        raise HTTPException(422, "Choose one of the Pages you administer")
    withdrawn = change_account(
        db,
        user,
        brand_id,
        "linkedin",
        adapter="linkedin",
        account_id=account["id"],
        handle=account["name"],
        tokens=grant.tokens,
        token_expires_at=grant.token_expires_at,
    )
    db.delete(grant)
    db.commit()
    return {"withdrawn": withdrawn}


@router.delete("/brands/{brand_id}/linkedin")
def disconnect(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id, Role.OWNER)
    withdrawn = change_account(db, user, brand_id, "linkedin")
    db.commit()
    return {"withdrawn": withdrawn}
