"""All database tables. An organisation is a client; it owns brands; brands own everything else."""

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def now() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    VIEWER = "viewer"
    EDITOR = "editor"
    APPROVER = "approver"
    OWNER = "owner"

    @property
    def rank(self) -> int:
        return list(Role).index(self)


class ItemStatus(StrEnum):
    QUEUED = "queued"
    GENERATING = "generating"
    IN_REVIEW = "in_review"
    FINALIZING = "finalizing"  # every variant is decided; the graph is wrapping up
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


class VariantStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
    NEEDS_ATTENTION = "needs_attention"


class CampaignStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    PLANNED = "planned"
    FAILED = "failed"


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def fk(target: str, **kw) -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey(target, ondelete="CASCADE"), index=True, **kw)


def ts(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), **kw)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = ts(default=now)
    deleted_at: Mapped[datetime | None] = ts()


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = ts(default=now)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id"),
        CheckConstraint("role in ('viewer','editor','approver','owner')", name="ck_membership_role"),
    )
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = fk("organizations.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    role: Mapped[str] = mapped_column(String(20))
    user: Mapped[User] = relationship()
    organization: Mapped[Organization] = relationship()


class Brand(Base):
    __tablename__ = "brands"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = fk("organizations.id")
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    created_at: Mapped[datetime] = ts(default=now)
    organization: Mapped[Organization] = relationship()
    profile: Mapped["BrandProfile"] = relationship(back_populates="brand", uselist=False)


class BrandProfile(Base):
    __tablename__ = "brand_profiles"
    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), primary_key=True)
    is_placeholder: Mapped[bool] = mapped_column(default=False)
    description: Mapped[str] = mapped_column(Text, default="")
    industry: Mapped[str] = mapped_column(String(200), default="")
    audience: Mapped[str] = mapped_column(Text, default="")
    tone: Mapped[str] = mapped_column(Text, default="")
    website: Mapped[str] = mapped_column(String(500), default="")
    topics: Mapped[list] = mapped_column(JSONB, default=list)
    competitors: Mapped[list] = mapped_column(JSONB, default=list)
    banned_words: Mapped[list] = mapped_column(JSONB, default=list)
    brand: Mapped[Brand] = relationship(back_populates="profile")


class PlatformConnection(Base):
    __tablename__ = "platform_connections"
    __table_args__ = (UniqueConstraint("brand_id", "platform"),)
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    platform: Mapped[str] = mapped_column(String(20))
    adapter: Mapped[str] = mapped_column(String(40), default="mock")
    handle: Mapped[str] = mapped_column(String(200), default="")
    # Changing adapter or account_id changes every fingerprint. Use app/connections.py, never set them directly.
    account_id: Mapped[str] = mapped_column(String(200), default="", server_default="")
    connected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    connected_at: Mapped[datetime | None] = ts()
    tokens: Mapped[str] = mapped_column(Text, default="", server_default="")  # encrypted
    token_expires_at: Mapped[datetime | None] = ts()


class OAuthGrant(Base):
    """A finished consent, waiting briefly for the person to choose which account to connect."""

    __tablename__ = "oauth_grants"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    tokens: Mapped[str] = mapped_column(Text)  # encrypted
    token_expires_at: Mapped[datetime] = ts()
    accounts: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts(default=now)


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    goal: Mapped[str] = mapped_column(Text)
    # What the team gave the Research Agent: [{"url", "read"}], where read is null until the agent has tried.
    links: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    platforms: Mapped[list] = mapped_column(JSONB)
    post_count: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default=CampaignStatus.QUEUED)
    summary: Mapped[str] = mapped_column(Text, default="")
    plan: Mapped[dict] = mapped_column(JSONB, default=dict)
    timing_hints: Mapped[list] = mapped_column(JSONB, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = ts(default=now)
    updated_at: Mapped[datetime] = ts(default=now, onupdate=now)
    brand: Mapped[Brand] = relationship()


class ResearchFinding(Base):
    __tablename__ = "research_findings"
    id: Mapped[uuid.UUID] = pk()
    campaign_id: Mapped[uuid.UUID] = fk("campaigns.id")
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSONB, default=list)


class ContentItem(Base):
    __tablename__ = "content_items"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    campaign_id: Mapped[uuid.UUID] = fk("campaigns.id")
    position: Mapped[int] = mapped_column(default=0)
    title: Mapped[str] = mapped_column(Text)
    angle: Mapped[str] = mapped_column(Text, default="")
    pillar: Mapped[str] = mapped_column(String(200), default="")
    keywords: Mapped[list] = mapped_column(JSONB, default=list)
    platforms: Mapped[list] = mapped_column(JSONB)
    utility: Mapped[dict] = mapped_column(JSONB, default=dict)
    master: Mapped[dict] = mapped_column(JSONB, default=dict)
    optimization: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default=ItemStatus.QUEUED, index=True)
    thread_id: Mapped[str] = mapped_column(String(80), default=lambda: str(uuid.uuid4()))
    review_notes: Mapped[str] = mapped_column(Text, default="")
    # What the reviewer decided, waiting for the paused graph to pick it up.
    pending_decision: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = ts(default=now)
    updated_at: Mapped[datetime] = ts(default=now, onupdate=now)
    campaign: Mapped[Campaign] = relationship()
    brand: Mapped[Brand] = relationship()
    variants: Mapped[list["ContentVariant"]] = relationship(back_populates="item", order_by="ContentVariant.platform")


class ContentVariant(Base):
    """One platform's version of a post. `content_hash` is always computed by a database trigger."""

    __tablename__ = "content_variants"
    __table_args__ = (UniqueConstraint("item_id", "platform"),)
    __mapper_args__ = {"eager_defaults": True}
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    item_id: Mapped[uuid.UUID] = fk("content_items.id")
    platform: Mapped[str] = mapped_column(String(20))
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    media: Mapped[list] = mapped_column(JSONB, default=list)
    content_hash: Mapped[str] = mapped_column(
        String(64), server_default=FetchedValue(), server_onupdate=FetchedValue()
    )
    status: Mapped[str] = mapped_column(String(20), default=VariantStatus.DRAFT, index=True)
    qa: Mapped[dict] = mapped_column(JSONB, default=dict)
    time_suggestions: Mapped[list] = mapped_column(JSONB, default=list)
    updated_at: Mapped[datetime] = ts(default=now, onupdate=now)
    item: Mapped[ContentItem] = relationship(back_populates="variants")
    brand: Mapped[Brand] = relationship()


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[uuid.UUID] = pk()
    variant_id: Mapped[uuid.UUID] = fk("content_variants.id")
    approved_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = ts(default=now)
    revoked_at: Mapped[datetime | None] = ts()
    revoked_reason: Mapped[str] = mapped_column(String(200), default="")


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (Index("ix_schedules_due", "publish_at"),)
    # One live schedule per variant; the row is deleted when cancelled.
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_variants.id", ondelete="CASCADE"), primary_key=True
    )
    publish_at: Mapped[datetime] = ts()
    scheduled_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = ts(default=now)


class Publication(Base):
    """Unique per variant: this row is the lock that prevents double posting."""

    __tablename__ = "publications"
    id: Mapped[uuid.UUID] = pk()
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("content_variants.id", ondelete="CASCADE"), unique=True)
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    platform: Mapped[str] = mapped_column(String(20))
    # Where it went, which may differ from what is connected now.
    adapter: Mapped[str] = mapped_column(String(40), default="mock", server_default="mock")
    account_id: Mapped[str] = mapped_column(String(200), default="", server_default="")
    status: Mapped[str] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(default=1)
    started_at: Mapped[datetime] = ts(default=now)
    published_at: Mapped[datetime | None] = ts()
    external_id: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(Text, default="")
    simulated: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str] = mapped_column(Text, default="")
    variant: Mapped[ContentVariant] = relationship()


class Metric(Base):
    __tablename__ = "metrics"
    id: Mapped[uuid.UUID] = pk()
    publication_id: Mapped[uuid.UUID] = fk("publications.id")
    collected_at: Mapped[datetime] = ts(default=now)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    likes: Mapped[int] = mapped_column(BigInteger, default=0)
    comments: Mapped[int] = mapped_column(BigInteger, default=0)
    shares: Mapped[int] = mapped_column(BigInteger, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, default=0)
    simulated: Mapped[bool] = mapped_column(default=False)


class Insight(Base):
    __tablename__ = "insights"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    simulated: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = ts(default=now)


class LearnedWeight(Base):
    """What past performance teaches the Strategy and Scheduling agents. 1.0 means average."""

    __tablename__ = "learned_weights"
    __table_args__ = (UniqueConstraint("brand_id", "kind", "key"),)
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    kind: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(300))
    weight: Mapped[float]
    samples: Mapped[int]
    simulated: Mapped[bool] = mapped_column(default=False)


class AiDraft(Base):
    """What the agent wrote for a post, to compare with what a person approved. See app/agents/style.py."""

    __tablename__ = "ai_drafts"
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_variants.id", ondelete="CASCADE"), primary_key=True
    )
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    content: Mapped[dict] = mapped_column(JSONB)
    # A fingerprint of the edit that suggestions have already used.
    learned: Mapped[str] = mapped_column(String(64), default="")


class StyleRule(Base):
    """How this brand likes its posts written. Agents only follow active rules, and only people make them active."""

    __tablename__ = "style_rules"
    __table_args__ = (
        UniqueConstraint("brand_id", "text"),
        CheckConstraint("status in ('suggested','active','dismissed')", name="ck_style_rule_status"),
    )
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    text: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(Text, default="")
    seen_in: Mapped[int] = mapped_column(default=0)
    of: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="suggested")
    created_at: Mapped[datetime] = ts(default=now)


class WebsiteAudit(Base):
    """One check of a brand's public website. See app/website/audit.py."""

    __tablename__ = "website_audits"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running, done or failed
    report: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = ts(default=now)


class MediaAsset(Base):
    __tablename__ = "media_assets"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300))
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = ts(default=now)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID] = fk("brands.id")
    campaign_id: Mapped[uuid.UUID | None] = fk("campaigns.id", nullable=True)
    item_id: Mapped[uuid.UUID | None] = fk("content_items.id", nullable=True)
    agent: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="running")
    model: Mapped[str] = mapped_column(String(100), default="")
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime] = ts(default=now)
    finished_at: Mapped[datetime | None] = ts()
    error: Mapped[str] = mapped_column(Text, default="")
    # Answers of a step that has not finished yet. Emptied when it does. See app/agents/runs.py.
    answers: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = pk()
    brand_id: Mapped[uuid.UUID | None] = fk("brands.id", nullable=True)
    variant_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = ts(default=now)
