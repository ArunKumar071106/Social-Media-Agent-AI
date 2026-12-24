import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Brand, Role, User, WebsiteAudit, now
from app.schemas import AuditCreate
from app.security import current_user, require_brand
from app.workers.tasks import audit_website, enqueue

router = APIRouter(prefix="/api/brands/{brand_id}/website", tags=["website"])
KEEP = 5
GIVE_UP = timedelta(minutes=10)


def _latest(db: Session, brand_id: uuid.UUID) -> list[WebsiteAudit]:
    rows = select(WebsiteAudit).where(WebsiteAudit.brand_id == brand_id)
    return list(db.scalars(rows.order_by(WebsiteAudit.created_at.desc(), WebsiteAudit.id)))


def _json(db: Session, brand_id: uuid.UUID) -> dict:
    audits = _latest(db, brand_id)
    done = [a for a in audits if a.status == "done"]
    shown = done[0] if done else None
    # Scores can be compared only for the same address.
    before = next((a for a in done[1:] if a.url == shown.url), None)
    newest = audits[0] if audits else None
    return {
        "running": bool(newest and newest.status == "running"),
        "error": newest.error if newest and newest.status == "failed" else "",
        "audit": shown and {"url": shown.url, "created_at": shown.created_at, **shown.report},
        "before": before
        and {"created_at": before.created_at, "scores": {k: s["score"] for k, s in before.report["scores"].items()}},
    }


@router.get("")
def get_audit(brand_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_brand(db, user, brand_id)
    return _json(db, brand_id)


@router.post("", status_code=202)
def start_audit(
    brand_id: uuid.UUID, body: AuditCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    require_brand(db, user, brand_id, Role.EDITOR)
    db.get(Brand, brand_id, with_for_update=True)
    audits = _latest(db, brand_id)
    if any(a.status == "running" and a.created_at > now() - GIVE_UP for a in audits):
        raise HTTPException(409, "An audit is already running. It takes up to two minutes.")
    for old in audits[KEEP - 1 :]:
        db.delete(old)
    audit = WebsiteAudit(brand_id=brand_id, url=body.url)
    db.add(audit)
    db.commit()
    enqueue(audit_website, audit.id)
    return _json(db, brand_id)
