import hashlib
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import MediaAsset, Role, User
from app.security import current_user, require_brand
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
    asset_id = uuid.uuid4()
    asset = MediaAsset(
        id=asset_id,
        brand_id=brand_id,
        filename=(file.filename or "upload")[:300],
        content_type=content_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=f"{brand_id}/{asset_id}",
    )
    get_storage().put(asset.storage_key, data, content_type)
    db.add(asset)
    db.commit()
    return {"id": asset.id, "filename": asset.filename, "content_type": content_type}


@router.get("/media/{asset_id}")
def download(asset_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(404, "Not found")
    require_brand(db, user, asset.brand_id)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"}
    return Response(get_storage().get(asset.storage_key), media_type=asset.content_type, headers=headers)
