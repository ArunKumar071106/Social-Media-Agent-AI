"""Request bodies accepted by the API."""

import re
import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.models import Role
from app.platforms.specs import PLATFORMS

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Tags = Annotated[list[ShortText], Field(max_length=50)]


def check_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone")
    return value


def public_page(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        raise ValueError(f"This is not a web address: {url[:200]}") from None
    if parts.scheme not in ("http", "https") or "." not in host or len(url) > 2000 or re.search(r"\s", url):
        raise ValueError(f"This is not a public web address: {url[:200]}")
    if parts.username or parts.password:
        raise ValueError("Remove the user name and password from the link")
    return url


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


def website(value: str) -> str:
    value = value.strip()
    return public_page(value if "://" in value else f"https://{value}")


class AuditCreate(BaseModel):
    url: Annotated[str, AfterValidator(website)]


class StyleRuleCreate(BaseModel):
    text: ShortText


class StyleRuleUpdate(StyleRuleCreate):
    status: Literal["active", "dismissed"]


Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]


class FindLinks(BaseModel):
    goal: Goal


class CampaignCreate(BaseModel):
    goal: Goal
    platforms: list[str] = Field(min_length=1, max_length=len(PLATFORMS))
    post_count: int = Field(ge=1, le=10)
    links: list[str] = Field(default=[], max_length=10)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20_000)] = ""

    @field_validator("links")
    @classmethod
    def public_pages(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(public_page(url) for url in value))

    @field_validator("platforms")
    @classmethod
    def known(cls, value: list[str]) -> list[str]:
        if unknown := set(value) - set(PLATFORMS):
            raise ValueError(f"Unknown platform: {', '.join(sorted(unknown))}")
        return [p for p in PLATFORMS if p in value]


class MediaUse(BaseModel):
    id: uuid.UUID
    alt: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class VariantUpdate(BaseModel):
    # An unknown field is refused, so a page from before an update cannot silently drop the images.
    model_config = ConfigDict(extra="forbid")

    content: dict[str, str | list[str]]
    media: list[MediaUse] = Field(default=[], max_length=10)
    # The version the editor was looking at, so two people cannot overwrite each other.
    content_hash: str


class ImageRequest(BaseModel):
    brief: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=10_000)] = ""


class AltTextRequest(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=10_000)] = ""


class ImproveRequest(BaseModel):
    field: Literal["title", "text", "hashtags"]
    # What is in the editor right now, saved or not.
    content: dict[str, str | list[str]]
    wish: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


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
