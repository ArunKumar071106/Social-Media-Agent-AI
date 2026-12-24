"""Style rules, and what the agents wrote before people edited it."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    brand = lambda: sa.Column("brand_id", sa.Uuid(), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False)  # noqa: E731
    op.create_table(
        "ai_drafts",
        sa.Column(
            "variant_id", sa.Uuid(), sa.ForeignKey("content_variants.id", ondelete="CASCADE"), primary_key=True
        ),
        brand(),
        sa.Column("content", JSONB(), nullable=False),
        sa.Column("learned", sa.String(64), nullable=False),
    )
    op.create_index("ix_ai_drafts_brand_id", "ai_drafts", ["brand_id"])
    op.create_table(
        "style_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        brand(),
        sa.Column("text", sa.String(200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("seen_in", sa.Integer(), nullable=False),
        sa.Column("of", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("brand_id", "text"),
        sa.CheckConstraint("status in ('suggested','active','dismissed')", name="ck_style_rule_status"),
    )
    op.create_index("ix_style_rules_brand_id", "style_rules", ["brand_id"])


def downgrade() -> None:
    op.drop_table("style_rules")
    op.drop_table("ai_drafts")
