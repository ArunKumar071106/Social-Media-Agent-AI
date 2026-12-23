from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import search
from app.config import get_settings
from app.db import get_db
from app.deletion import confirm, delete_account
from app.models import Membership, User
from app.platforms.specs import specs_json
from app.schemas import Confirm, DevLogin
from app.security import current_user, start_session

router = APIRouter(prefix="/api", tags=["auth"])
oauth = OAuth()
if get_settings().google_login_enabled:
    oauth.register(
        "google",
        client_id=get_settings().google_client_id,
        client_secret=get_settings().google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
    )


def find_or_create_user(db: Session, email: str, name: str = "") -> User:
    email = email.strip().lower()
    db.execute(insert(User).values(email=email, name=name).on_conflict_do_nothing())
    user = db.scalars(select(User).where(User.email == email)).one()
    if name and not user.name:
        user.name = name
    db.commit()
    return user


@router.get("/config")
def public_config():
    s = get_settings()
    return {
        "demo_ai": not s.use_gemini,
        "google_login": s.google_login_enabled,
        "dev_login": s.dev_login_enabled,
        "linkedin": s.linkedin_enabled,
        "find_links": search.available(),
        "create_images": s.can_create_images,
        "privacy_policy_url": s.privacy_policy_url,
        "platforms": specs_json(),
    }


@router.get("/auth/me")
def me(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    memberships = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name or user.email.split("@")[0],
        "csrf": request.session["csrf"],
        "organizations": [
            {"id": m.organization_id, "name": m.organization.name, "role": m.role} for m in memberships
        ],
    }


@router.post("/auth/dev-login")
def dev_login(body: DevLogin, request: Request, db: Session = Depends(get_db)):
    if not get_settings().dev_login_enabled:
        raise HTTPException(404, "Not found")
    start_session(request, find_or_create_user(db, body.email))
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, _: User = Depends(current_user)):
    request.session.clear()
    return {"ok": True}


@router.post("/account/delete")
def close_account(body: Confirm, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    confirm(body.confirm, user.email)
    delete_account(db, user)
    db.commit()
    request.session.clear()
    return {"ok": True}


@router.get("/auth/google/login")
async def google_login(request: Request):
    if not get_settings().google_login_enabled:
        raise HTTPException(404, "Google sign-in is not configured")
    callback = f"{get_settings().public_url}/api/auth/google/callback"
    return await oauth.google.authorize_redirect(request, callback)


@router.get("/auth/google/callback")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    home = get_settings().public_url
    if not get_settings().google_login_enabled:
        raise HTTPException(404, "Google sign-in is not configured")
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError:
        return RedirectResponse(f"{home}/login?error=google")
    info = token.get("userinfo") or {}
    # Invitations are matched by email, so an unverified address must never be trusted.
    if not info.get("email") or info.get("email_verified") is not True:
        return RedirectResponse(f"{home}/login?error=unverified")
    start_session(request, find_or_create_user(db, info["email"], info.get("name", "")))
    return RedirectResponse(home)
