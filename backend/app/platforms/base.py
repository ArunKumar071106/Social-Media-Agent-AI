"""The contract every platform integration implements. Only `app/publishing/service.py` may call it."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


class PublishRejected(Exception):
    """The platform definitely did not publish. Raise this only when that is certain.

    Any other exception means the outcome is unknown, and a person has to check.
    """


@dataclass(frozen=True)
class Account:
    id: str = ""
    # Kept out of repr so it cannot end up in a log line.
    token: str = field(default="", repr=False)


def _no_file(media: dict) -> bytes:
    raise PublishRejected("The media file is not available")


@dataclass(frozen=True)
class Post:
    # Send this as the platform's idempotency key where one is supported.
    key: uuid.UUID
    platform: str
    text: str
    content: dict
    media: list[dict] = field(default_factory=list)
    # Returns the approved bytes for one entry of `media`.
    load: Callable[[dict], bytes] = field(default=_no_file, repr=False)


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

    def publish(self, post: Post, account: Account) -> Published: ...

    def metrics(self, platform: str, external_id: str, published_at: datetime, account: Account) -> Numbers: ...
