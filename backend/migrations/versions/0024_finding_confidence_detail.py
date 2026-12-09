"""Numeric confidence breakdown on findings.

Adds one nullable JSON column. Existing rows stay null and the API treats null as absent, so
old findings and old clients are unaffected.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0024_finding_confidence_detail"
down_revision = "0023_case_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column(
            "confidence_detail",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("findings", "confidence_detail")
