"""Request bodies accepted by the API."""

import uuid
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, EmailStr, Field, StringConstraints, field_validator

from app.models import Role
from app.platforms.specs import PLATFORMS

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Tags = Annotated[list[ShortText], Field(max_length=50)]


def check_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone")
    return value


class Confirm(BaseModel):
    confirm: str


class DevLogin(BaseModel):
    email: EmailStr


class OrgCreate(BaseModel):
    name: ShortText


class MemberUpsert(BaseModel):
    email: EmailStr
    role: Role


class BrandCreate(BaseModel):
    name: ShortText
    timezone: str = "Asia/Kolkata"
    _tz = field_validator("timezone")(check_timezone)


class BrandUpdate(BrandCreate):
    description: Text = ""
    industry: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    audience: Text = ""
    tone: Text = ""
    website: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    topics: Tags = []
    competitors: Tags = []
    banned_words: Tags = []


class CampaignCreate(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]
    platforms: list[str] = Field(min_length=1, max_length=len(PLATFORMS))
    post_count: int = Field(ge=1, le=10)

    @field_validator("platforms")
    @classmethod
    def known(cls, value: list[str]) -> list[str]:
        if unknown := set(value) - set(PLATFORMS):
            raise ValueError(f"Unknown platform: {', '.join(sorted(unknown))}")
        return [p for p in PLATFORMS if p in value]


class VariantUpdate(BaseModel):
    content: dict[str, str | list[str]]
    media_ids: list[uuid.UUID] = Field(default=[], max_length=10)
    # The version the editor was looking at, so two people cannot overwrite each other.
    content_hash: str


class ApproveRequest(BaseModel):
    # The version the reviewer actually read. Approval fails if the content changed since.
    content_hash: str


class ChangeRequest(BaseModel):
    notes: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=3000)]


class ScheduleRequest(BaseModel):
    """`local_time` is wall-clock time in the brand's timezone, without an offset."""

    local_time: datetime | None = None
    publish_now: bool = False


class ResolveRequest(BaseModel):
    outcome: Literal["published", "not_published"]
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
