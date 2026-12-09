"""Case graph: links between one owner's cases.

New table only. Nothing reads it until the graph routes are called, so applying this
migration changes no existing behaviour.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0023_case_graph"
down_revision = "0022_accounts_and_login"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    op.create_table(
        "case_edges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("case_a_id", sa.Uuid(), nullable=False),
        sa.Column("case_b_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("strength", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="SUGGESTED"),
        sa.Column("reasons", json_type, nullable=False),
        sa.Column("shared_features", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("case_a_id <> case_b_id", name=op.f("ck_case_edges_not_self")),
        sa.CheckConstraint(
            "strength IN ('SUGGESTED', 'STRONG')", name=op.f("ck_case_edges_strength_valid")
        ),
        sa.CheckConstraint(
            "status IN ('SUGGESTED', 'CONFIRMED', 'REJECTED')",
            name=op.f("ck_case_edges_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_case_edges_owner_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["case_a_id"],
            ["investigations.id"],
            name=op.f("fk_case_edges_case_a_id_investigations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["case_b_id"],
            ["investigations.id"],
            name=op.f("fk_case_edges_case_b_id_investigations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_edges")),
        sa.UniqueConstraint("owner_id", "case_a_id", "case_b_id", name="uq_case_edges_pair"),
    )
    op.create_index(op.f("ix_case_edges_owner_id"), "case_edges", ["owner_id"])
    op.create_index(op.f("ix_case_edges_case_a_id"), "case_edges", ["case_a_id"])
    op.create_index(op.f("ix_case_edges_case_b_id"), "case_edges", ["case_b_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_case_edges_case_b_id"), table_name="case_edges")
    op.drop_index(op.f("ix_case_edges_case_a_id"), table_name="case_edges")
    op.drop_index(op.f("ix_case_edges_owner_id"), table_name="case_edges")
    op.drop_table("case_edges")
