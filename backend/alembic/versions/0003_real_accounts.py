"""Real accounts: approval covers the destination, and publications remember where they went."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Simulated destinations add nothing to the fingerprint, so approvals made before this migration stay valid.
GUARD = """
CREATE OR REPLACE FUNCTION guard_variant() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE destination text;
BEGIN
  IF TG_OP = 'UPDATE'
     AND NEW.status IN ('published', 'needs_attention', 'failed')
     AND OLD.status IN ('publishing', 'published', 'needs_attention')
     AND (NEW.platform, NEW.content, NEW.media) IS NOT DISTINCT FROM (OLD.platform, OLD.content, OLD.media)
  THEN
    -- Recording what happened to an attempt. It went to the account connected at the time.
    NEW.content_hash := OLD.content_hash;
  ELSE
    SELECT E'\\n' || c.adapter || E'\\n' || c.account_id INTO destination
      FROM platform_connections c
      WHERE c.brand_id = NEW.brand_id AND c.platform = NEW.platform AND c.adapter <> 'mock';
    NEW.content_hash := encode(sha256(convert_to(
      NEW.platform || E'\\n' || NEW.content::text || E'\\n' || NEW.media::text || coalesce(destination, ''),
      'UTF8')), 'hex');
  END IF;
  IF NEW.status IN ('approved', 'scheduled', 'publishing', 'published') AND NOT EXISTS (
    SELECT 1 FROM approvals a
    WHERE a.variant_id = NEW.id AND a.content_hash = NEW.content_hash AND a.revoked_at IS NULL
  ) THEN
    RAISE EXCEPTION 'variant % has no valid human approval for this exact content and account', NEW.id
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.add_column("platform_connections", sa.Column("account_id", sa.String(200), nullable=False, server_default=""))
    op.add_column("platform_connections", sa.Column("connected_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_connection_user", "platform_connections", "users", ["connected_by"], ["id"], ondelete="SET NULL"
    )
    for name in ("connected_at", "token_expires_at"):
        op.add_column("platform_connections", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("platform_connections", sa.Column("tokens", sa.Text(), nullable=False, server_default=""))
    op.add_column("publications", sa.Column("adapter", sa.String(40), nullable=False, server_default="mock"))
    op.add_column("publications", sa.Column("account_id", sa.String(200), nullable=False, server_default=""))
    op.create_table(
        "oauth_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("brand_id", sa.Uuid(), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tokens", sa.Text(), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accounts", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_oauth_grants_brand_id"), "oauth_grants", ["brand_id"])
    op.create_index(op.f("ix_oauth_grants_user_id"), "oauth_grants", ["user_id"])
    op.execute(GUARD)


def downgrade() -> None:
    raise NotImplementedError("Going back would drop the check that protects real accounts")
