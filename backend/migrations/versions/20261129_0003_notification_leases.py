"""add leases for asynchronous notification delivery"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("locked_until", sa.DateTime(timezone=True)))
    op.create_index("ix_notifications_delivery_lease", "notifications", ["channel", "status", "locked_until"])


def downgrade() -> None:
    op.drop_index("ix_notifications_delivery_lease", table_name="notifications")
    op.drop_column("notifications", "locked_until")
