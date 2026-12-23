import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import find_or_create_user
from app.db import get_db
from app.deletion import confirm, delete_client
from app.models import Brand, BrandProfile, Membership, Organization, PlatformConnection, Role, User
from app.platforms.specs import PLATFORMS
from app.schemas import BrandCreate, BrandUpdate, Confirm, MemberUpsert, OrgCreate
from app.security import current_user, require_brand, require_org

router = APIRouter(prefix="/api", tags=["brands"])
PROFILE_FIELDS = (
    "description",
    "industry",
    "audience",
    "tone",
    "website",
    "topics",
    "competitors",
    "banned_words",
)


def create_brand(db: Session, organization_id: uuid.UUID, name: str, timezone: str, **profile) -> Brand:
    brand = Brand(organization_id=organization_id, name=name, timezone=timezone)
    db.add(brand)
    db.flush()
    db.add(BrandProfile(brand_id=brand.id, **profile))
    db.add_all(PlatformConnection(brand_id=brand.id, platform=p) for p in PLATFORMS)
    db.flush()
    return brand


def brand_json(brand: Brand, role: Role | str) -> dict:
    return {
        "id": brand.id,
        "name": brand.name,
        "timezone": brand.timezone,
        "organization": {"id": brand.organization_id, "name": brand.organization.name},
        "role": role,
        "is_placeholder": brand.profile.is_placeholder,
        **{f: getattr(brand.profile, f) for f in PROFILE_FIELDS},
    }


@router.post("/orgs", status_code=201)
def create_org(body: OrgCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = Organization(name=body.name)
    db.add(org)
    db.flush()
    db.add(Membership(organization_id=org.id, user_id=user.id, role=Role.OWNER))
    db.commit()
    return {"id": org.id, "name": org.name}


@router.post("/orgs/{org_id}/delete")
def delete_org(org_id: uuid.UUID, body: Confirm, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id, Role.OWNER)
    confirm(body.confirm, db.get(Organization, org_id).name)
    delete_client(db, user, org_id)
    db.commit()
    return {"ok": True}


@router.get("/orgs/{org_id}/members")
def list_members(org_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id)
    rows = db.scalars(select(Membership).join(User).where(Membership.organization_id == org_id)).all()
    return [{"id": m.id, "email": m.user.email, "name": m.user.name, "role": m.role} for m in rows]


def _keep_an_owner(db: Session, org_id: uuid.UUID) -> None:
    owners = db.scalar(
        select(func.count()).where(Membership.organization_id == org_id, Membership.role == Role.OWNER)
    )
    if not owners:
        raise HTTPException(409, "A client needs at least one owner")


@router.put("/orgs/{org_id}/members")
def upsert_member(
    org_id: uuid.UUID,
    body: MemberUpsert,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_org(db, user, org_id, Role.OWNER)
    member = find_or_create_user(db, body.email)
    db.get(Organization, org_id, with_for_update=True)
    row = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == member.id))
    if row:
        row.role = body.role
    else:
        db.add(Membership(organization_id=org_id, user_id=member.id, role=body.role))
    db.flush()
    _keep_an_owner(db, org_id)
    db.commit()
    return {"ok": True}


@router.delete("/orgs/{org_id}/members/{member_id}")
def remove_member(
    org_id: uuid.UUID,
    member_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_org(db, user, org_id, Role.OWNER)
    db.get(Organization, org_id, with_for_update=True)
    row = db.get(Membership, member_id)
    if row is None or row.organization_id != org_id:
        raise HTTPException(404, "Not found")
    db.delete(row)
    db.flush()
    _keep_an_owner(db, org_id)
    db.commit()
    return {"ok": True}


@router.get("/brands")
def list_brands(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Brand, Membership.role)
        .join(Membership, Membership.organization_id == Brand.organization_id)
        .where(Membership.user_id == user.id)
        .order_by(Brand.name)
    ).all()
    return [brand_json(brand, role) for brand, role in rows]


@router.post("/orgs/{org_id}/brands", status_code=201)
def add_brand(
    org_id: uuid.UUID,
    body: BrandCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    role = require_org(db, user, org_id, Role.OWNER)
    brand = create_brand(db, org_id, body.name, body.timezone)
    db.commit()
    return brand_json(brand, role)


@router.put("/brands/{brand_id}")
def update_brand(
    brand_id: uuid.UUID,
    body: BrandUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    brand = require_brand(db, user, brand_id, Role.EDITOR)
    brand.name, brand.timezone = body.name, body.timezone
    for f in PROFILE_FIELDS:
        setattr(brand.profile, f, getattr(body, f))
    brand.profile.is_placeholder = False
    db.commit()
    return brand_json(brand, require_org(db, user, brand.organization_id))
