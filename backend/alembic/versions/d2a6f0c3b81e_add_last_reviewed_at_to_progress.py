"""add last_reviewed_at to progress

Revision ID: d2a6f0c3b81e
Revises: b4e7c1a9d2f3
Create Date: 2026-11-04 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d2a6f0c3b81e"
down_revision: str | None = "b4e7c1a9d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "progress", sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Ease factor drops only after a review, so forgotten cards are found by it too.
    op.execute(
        "UPDATE progress SET last_reviewed_at = updated_at "
        "WHERE repetition > 0 OR ease_factor <> 2.5"
    )


def downgrade() -> None:
    op.drop_column("progress", "last_reviewed_at")
