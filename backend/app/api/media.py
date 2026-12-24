import hashlib
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import visuals
from app.agents.runs import agent_run
from app.config import get_settings
from app.db import get_db
from app.llm.base import LLMError, explain
from app.models import AgentRun, MediaAsset, Role, User, now
from app.platforms.specs import SPECS
from app.schemas import AltTextRequest, ImageRequest
from app.security import current_user, require_brand, require_variant
from app.storage import get_storage

router = APIRouter(prefix="/api", tags=["media"])


def sniff(data: bytes) -> str | None:
    """Decide the type from the bytes. The browser's claim and the file name are not trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp":
        return "video/mp4"
    return None


@router.post("/brands/{brand_id}/media", status_code=201)
def upload(
    brand_id: uuid.UUID,
    file: UploadFile,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_brand(db, user, brand_id, Role.EDITOR)
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Files can be up to {get_settings().max_upload_mb} MB")
    content_type = sniff(data)
    if content_type is None:
        raise HTTPException(415, "Upload a JPEG, PNG, WebP or MP4 file")
    asset = store(db, brand_id, file.filename or "upload", content_type, data)
    db.commit()
    return asset_json(asset)


def store(db: Session, brand_id: uuid.UUID, name: str, content_type: str, data: bytes, ai=False) -> MediaAsset:
    asset_id = uuid.uuid4()
    asset = MediaAsset(
        id=asset_id,
        brand_id=brand_id,
        filename=name[:300],
        content_type=content_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=f"{brand_id}/{asset_id}",
        ai_generated=ai,
    )
    get_storage().put(asset.storage_key, data, content_type)
    db.add(asset)
    return asset


def asset_json(asset: MediaAsset) -> dict:
    return {
        "id": asset.id,
        "filename": asset.filename,
        "content_type": asset.content_type,
        "ai": asset.ai_generated,
    }


@router.post("/variants/{variant_id}/image", status_code=201)
def create_image(
    variant_id: uuid.UUID,
    body: ImageRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Makes a picture for the editor. It joins the post only when the person saves."""
    settings = get_settings()
    v = require_variant(db, user, variant_id, Role.EDITOR)
    if not settings.can_create_images:
        raise HTTPException(409, "Creating images is off. Set GEMINI_IMAGE_MODEL in .env to turn it on.")
    if not SPECS[v.platform].image_shape:
        raise HTTPException(422, f"{SPECS[v.platform].label} needs a video. Upload one instead.")
    brand_id, platform, ids = v.brand_id, v.platform, (v.brand_id, v.item.campaign_id, v.item_id)
    timezone = v.brand.timezone
    # One request at a time counts and claims a place, so clicks at the same moment cannot pass the limit.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"images:{brand_id}", 0))))
    recent = AgentRun.started_at > now() - timedelta(days=1)
    used = db.scalar(
        select(func.count()).where(AgentRun.brand_id == brand_id, AgentRun.agent == "create_image", recent)
    )
    if used >= settings.max_images_per_day:
        raise HTTPException(429, f"This brand reached its limit of {settings.max_images_per_day} images in 24 hours")
    try:
        with agent_run("create_image", *ids, quick=True) as llm:
            db.commit()  # the run above is saved and counted; free the lock while the model works
            data = visuals.create(llm, platform, body.brief, body.text)
            content_type = sniff(data)
            if content_type not in ("image/jpeg", "image/png"):
                raise LLMError("Gemini returned a file that is not a JPEG or PNG image")
    except LLMError as exc:
        raise HTTPException(502, explain(exc, timezone)) from exc
    asset = store(db, brand_id, f"ai-image.{content_type.split('/')[1]}", content_type, data, ai=True)
    db.commit()
    return asset_json(asset)


@router.post("/media/{asset_id}/alt-text")
def suggest_alt_text(
    asset_id: uuid.UUID,
    body: AltTextRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(404, "Not found")
    timezone = require_brand(db, user, asset.brand_id, Role.EDITOR).timezone
    if not asset.content_type.startswith("image/"):
        raise HTTPException(422, "Alt text is for images")
    brand_id, key, content_type = asset.brand_id, asset.storage_key, asset.content_type
    db.rollback()  # do not hold a connection while waiting for the model
    try:
        with agent_run("alt_text", brand_id, quick=True) as llm:
            alt = visuals.describe(llm, get_storage().get(key), content_type, body.text)
    except LLMError as exc:
        raise HTTPException(502, explain(exc, timezone)) from exc
    return {"alt": alt}


@router.get("/media/{asset_id}")
def download(asset_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(404, "Not found")
    require_brand(db, user, asset.brand_id)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"}
    return Response(get_storage().get(asset.storage_key), media_type=asset.content_type, headers=headers)
