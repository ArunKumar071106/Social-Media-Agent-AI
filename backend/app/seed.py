"""Creates the CodeDock brand, with a clearly marked placeholder profile, if there are no brands yet."""

from sqlalchemy import select

from app.api.auth import find_or_create_user
from app.api.brands import create_brand
from app.config import get_settings
from app.db import SessionLocal
from app.models import Brand, Membership, Organization, Role

PLACEHOLDER = {
    "is_placeholder": True,
    "description": "PLACEHOLDER: CodeDock is a technology brand. Replace this with what CodeDock really does.",
    "industry": "Software and technology (placeholder)",
    "audience": "PLACEHOLDER: developers, startup founders and technology decision makers.",
    "tone": "PLACEHOLDER: clear, practical, friendly and confident. No hype.",
    "topics": ["AI in software development", "Developer productivity", "Building digital products"],
    "banned_words": ["guaranteed results", "game-changer"],
}


def seed() -> None:
    with SessionLocal() as db:
        # Not a check for the name: people may rename or delete CodeDock.
        if db.scalar(select(Brand.id).limit(1)):
            print("There is already a brand")
            return
        owner = find_or_create_user(db, get_settings().owner_email)
        org = Organization(name="CodeDock")
        db.add(org)
        db.flush()
        db.add(Membership(organization_id=org.id, user_id=owner.id, role=Role.OWNER))
        create_brand(db, org.id, "CodeDock", "Asia/Kolkata", **PLACEHOLDER)
        db.commit()
        print(f"Created CodeDock, owned by {owner.email}")


if __name__ == "__main__":
    seed()
