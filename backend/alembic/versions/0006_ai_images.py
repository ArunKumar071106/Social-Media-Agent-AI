"""Remember which images were made with AI."""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media_assets", sa.Column("ai_generated", sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    op.drop_column("media_assets", "ai_generated")
