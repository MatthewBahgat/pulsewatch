"""add scheduled uptime check idempotency key"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("uptime_checks", sa.Column("scheduled_for", sa.DateTime(timezone=True)))
    op.create_index(
        "uq_uptime_checks_website_scheduled",
        "uptime_checks",
        ["website_id", "scheduled_for"],
        unique=True,
        postgresql_where=sa.text("scheduled_for IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_uptime_checks_website_scheduled", table_name="uptime_checks")
    op.drop_column("uptime_checks", "scheduled_for")
