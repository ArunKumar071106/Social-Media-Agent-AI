import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def record(
    db: Session,
    action: str,
    *,
    brand_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    **detail,
) -> None:
    db.add(AuditLog(action=action, brand_id=brand_id, variant_id=variant_id, user_id=user_id, detail=detail))
