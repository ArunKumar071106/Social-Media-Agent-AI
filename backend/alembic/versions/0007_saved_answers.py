"""Keep the answers a step already has, so trying again does not ask for them twice."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("answers", JSONB(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("agent_runs", "answers")
