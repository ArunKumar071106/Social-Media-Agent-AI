"""The contract every platform integration implements. Only `app/publishing/service.py` may call it."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


class PublishRejected(Exception):
    """The platform definitely did not publish. Raise this only when that is certain.

    Any other exception means the outcome is unknown, and a person has to check.
    """


@dataclass(frozen=True)
class Post:
    # Send this as the platform's idempotency key where one is supported.
    key: uuid.UUID
    platform: str
    text: str
    content: dict
    media: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Published:
    external_id: str
    url: str = ""


@dataclass(frozen=True)
class Numbers:
    impressions: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    clicks: int = 0


class PlatformAdapter(Protocol):
    simulated: bool

    def publish(self, post: Post) -> Published: ...

    def metrics(self, platform: str, external_id: str, published_at: datetime) -> Numbers: ...
