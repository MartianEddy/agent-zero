"""Index the WhatsApp sender reference stored in submission metadata.

Every WhatsApp case lookup (status, result, history, retry), the web's read access to a
signed-in person's WhatsApp cases and the case graph filter on
``submissions.source_metadata ->> 'sender_ref'``. Without an index each lookup scans the table.
PostgreSQL only; other dialects (tests) have no use for it. Additive and reversible.
"""

from alembic import op

revision = "0025_submission_sender_ref_index"
down_revision = "0024_finding_confidence_detail"
branch_labels = None
depends_on = None

INDEX = "ix_submissions_sender_ref"


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {INDEX} ON submissions ((source_metadata ->> 'sender_ref')) "
        "WHERE source_metadata ->> 'sender_ref' IS NOT NULL"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
