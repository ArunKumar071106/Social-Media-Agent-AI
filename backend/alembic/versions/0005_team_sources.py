"""Research comes from links and notes the team adds. Removes what came from Google Search, as its terms require."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("links", postgresql.JSONB(), nullable=False, server_default="[]"))
    op.add_column("campaigns", sa.Column("notes", sa.Text(), nullable=False, server_default=""))
    # Posts stay. Time suggestions are worked out again when someone opens the scheduler.
    op.execute(
        "UPDATE content_variants v SET time_suggestions = '[]' FROM content_items i, campaigns c "
        "WHERE i.id = v.item_id AND c.id = i.campaign_id AND c.timing_hints <> '[]'"
    )
    op.execute("DELETE FROM research_findings")
    op.execute("UPDATE campaigns SET summary = '', timing_hints = '[]'")


def downgrade() -> None:
    op.drop_column("campaigns", "notes")
    op.drop_column("campaigns", "links")
