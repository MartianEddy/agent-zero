"""Remember which account a merged-away account was folded into.

Lets a sign-in or session that raced a merge land on the surviving account. Additive,
nullable, reversible.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_account_merged_into"
down_revision = "0026_account_owned_whatsapp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.add_column(sa.Column("merged_into_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_accounts_merged_into", "accounts", ["merged_into_id"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.drop_constraint("fk_accounts_merged_into", type_="foreignkey")
        batch.drop_column("merged_into_id")
