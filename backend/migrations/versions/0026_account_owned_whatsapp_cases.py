"""Re-point WhatsApp cases, conversations and preferences to the sender's own account.

Until now every WhatsApp case, conversation and notification preference was stored under one
shared owner (``settings.whatsapp_owner_id``); only the keyed ``sender_ref`` told people apart.
From here each case is owned by the account that holds the sender's reference in
``account_identities``, so a person sees the same cases on WhatsApp and on the web.

This is a data migration with no schema change. ``backfill(connection)``:

1. collects every distinct ``sender_ref`` from ``whatsapp_conversations``,
   ``whatsapp_notification_preferences`` and WhatsApp ``submissions`` (older submissions that
   lack ``sender_ref`` are resolved through ``source_metadata['conversation_id']``);
2. finds the account holding each reference, or creates ``users`` + ``accounts`` +
   ``account_identities`` (kind ``bsuid``) for it;
3. updates ``investigations.owner_id`` (WHATSAPP channel only), ``whatsapp_conversations.owner_id``
   and ``whatsapp_notification_preferences.owner_id`` to that account's ``user_id``;
4. logs the counts and any WhatsApp investigations that could not be resolved. Those orphans
   are left untouched and never deleted.

ClickCast cases (submission ``source_metadata.platform == "clickcast"``) belong to a separate
integration with its own owner and are never moved.

Every row it moves is recorded in ``account_owner_moves`` (table, row id, previous owner), so the
move can be reversed by ``downgrade()``.

It is idempotent: a second run finds the accounts it created and has nothing left to move. A
conversation or preference row is skipped (and logged) when the target owner already has a row
for the same ``sender_ref``, so ``(owner_id, sender_ref)`` uniqueness is never violated.
JSON is handled in Python, so it behaves the same on SQLite and PostgreSQL.

downgrade() puts every recorded row back under its previous owner and drops the move log.
Accounts created by the backfill are kept (they are harmless). Rows written after the migration
for new senders have no recorded owner and stay with their account.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from alembic import op

revision = "0026_account_owned_whatsapp"
down_revision = "0025_submission_sender_ref_index"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

users = sa.table(
    "users",
    sa.column("id", sa.Uuid()),
    sa.column("external_subject", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
accounts = sa.table(
    "accounts",
    sa.column("id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
identities = sa.table(
    "account_identities",
    sa.column("id", sa.Uuid()),
    sa.column("account_id", sa.Uuid()),
    sa.column("identity_ref", sa.String()),
    sa.column("kind", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
investigations = sa.table(
    "investigations",
    sa.column("id", sa.Uuid()),
    sa.column("owner_id", sa.Uuid()),
    sa.column("channel", sa.String()),
)
submissions = sa.table(
    "submissions",
    sa.column("id", sa.Uuid()),
    sa.column("investigation_id", sa.Uuid()),
    sa.column("channel", sa.String()),
    sa.column("source_metadata", sa.JSON()),
)
conversations = sa.table(
    "whatsapp_conversations",
    sa.column("id", sa.Uuid()),
    sa.column("owner_id", sa.Uuid()),
    sa.column("sender_ref", sa.String()),
    sa.column("last_inbound_at", sa.DateTime(timezone=True)),
    sa.column("expires_at", sa.DateTime(timezone=True)),
    sa.column("recipient_encrypted", sa.Text()),
)
preferences = sa.table(
    "whatsapp_notification_preferences",
    sa.column("id", sa.Uuid()),
    sa.column("owner_id", sa.Uuid()),
    sa.column("sender_ref", sa.String()),
    sa.column("notifications_disabled", sa.Boolean()),
)

MOVES = "account_owner_moves"
_moves_metadata = sa.MetaData()
moves = sa.Table(
    MOVES,
    _moves_metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("table_name", sa.String(60), nullable=False),
    sa.Column("row_id", sa.Uuid(), nullable=False),
    sa.Column("old_owner_id", sa.Uuid(), nullable=False),
    sa.Column("moved_at", sa.DateTime(timezone=True), nullable=False),
)
_TABLES = {
    "investigations": investigations,
    "whatsapp_conversations": conversations,
    "whatsapp_notification_preferences": preferences,
}


def _ensure_moves_table(connection: sa.Connection) -> None:
    if not sa.inspect(connection).has_table(MOVES):
        moves.create(connection)


def _record(connection: sa.Connection, table_name: str, row_id: object, old_owner: object) -> None:
    connection.execute(
        sa.insert(moves).values(
            id=uuid4(),
            table_name=table_name,
            row_id=_as_uuid(row_id),
            old_owner_id=_as_uuid(old_owner),
            moved_at=datetime.now(UTC),
        )
    )


def _as_uuid(value: object) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _whatsapp_channel(table: sa.TableClause) -> sa.ColumnElement[bool]:
    # The column is a native enum on PostgreSQL; compare as text so no enum cast is needed.
    return sa.cast(table.c.channel, sa.String) == "WHATSAPP"


def _metadata(value: object) -> dict:
    if isinstance(value, str):
        import json

        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _account_user_id(connection: sa.Connection, sender_ref: str, stats: dict[str, int]) -> UUID:
    row = connection.execute(
        sa.select(accounts.c.user_id)
        .select_from(identities.join(accounts, accounts.c.id == identities.c.account_id))
        .where(identities.c.identity_ref == sender_ref)
    ).first()
    if row is not None:
        stats["accounts_reused"] += 1
        return _as_uuid(row[0])
    now = datetime.now(UTC)
    user_id, account_id = uuid4(), uuid4()
    connection.execute(
        sa.insert(users).values(
            id=user_id, external_subject=f"account:{account_id}", created_at=now
        )
    )
    connection.execute(sa.insert(accounts).values(id=account_id, user_id=user_id, created_at=now))
    connection.execute(
        sa.insert(identities).values(
            id=uuid4(),
            account_id=account_id,
            identity_ref=sender_ref,
            kind="bsuid",
            created_at=now,
        )
    )
    stats["accounts_created"] += 1
    return user_id


def _move_keyed_rows(
    connection: sa.Connection,
    table: sa.TableClause,
    table_name: str,
    sender_ref: str,
    user_id: UUID,
    stats: dict[str, int],
    label: str,
) -> None:
    rows = (
        connection.execute(sa.select(table).where(table.c.sender_ref == sender_ref))
        .mappings()
        .all()
    )
    target = next((r for r in rows if _as_uuid(r["owner_id"]) == user_id), None)
    for row in rows:
        if _as_uuid(row["owner_id"]) == user_id:
            continue
        if target is None:
            _record(connection, table_name, row["id"], row["owner_id"])
            connection.execute(
                sa.update(table).where(table.c.id == row["id"]).values(owner_id=user_id)
            )
            stats[f"{label}_moved"] += 1
            target = {**row, "owner_id": user_id}
            continue
        # The target already has a row for this sender: keep it, fold in what matters.
        stats[f"{label}_skipped"] += 1
        logger.warning("0026: %s %s not moved; target owner already has a row", label, row["id"])
        if label == "conversations":
            newer = (row["last_inbound_at"] or datetime.min.replace(tzinfo=UTC)) > (
                target["last_inbound_at"] or datetime.min.replace(tzinfo=UTC)
            )
            if newer and row["recipient_encrypted"]:
                connection.execute(
                    sa.update(table)
                    .where(table.c.id == target["id"])
                    .values(
                        last_inbound_at=row["last_inbound_at"],
                        expires_at=row["expires_at"],
                        recipient_encrypted=row["recipient_encrypted"],
                    )
                )
        elif row["notifications_disabled"] and not target["notifications_disabled"]:
            connection.execute(
                sa.update(table)
                .where(table.c.id == target["id"])
                .values(notifications_disabled=True)
            )


def backfill(connection: sa.Connection) -> dict[str, int]:
    """Give every WhatsApp sender an account and move their rows to it. Returns counters."""
    _ensure_moves_table(connection)
    stats = {
        "senders": 0,
        "accounts_created": 0,
        "accounts_reused": 0,
        "investigations_moved": 0,
        "conversations_moved": 0,
        "conversations_skipped": 0,
        "preferences_moved": 0,
        "preferences_skipped": 0,
        "orphans": 0,
    }

    conversation_refs = {
        str(_as_uuid(row_id)): ref
        for row_id, ref in connection.execute(
            sa.select(conversations.c.id, conversations.c.sender_ref)
        )
    }

    # investigation id -> sender_ref, from WhatsApp submissions. ClickCast is a separate
    # integration with its own owner; its cases are never touched.
    case_sender: dict[UUID, str] = {}
    clickcast: set[UUID] = set()
    for investigation_id, meta in connection.execute(
        sa.select(submissions.c.investigation_id, submissions.c.source_metadata).where(
            _whatsapp_channel(submissions)
        )
    ):
        meta = _metadata(meta)
        if meta.get("platform") == "clickcast":
            clickcast.add(_as_uuid(investigation_id))
            continue
        ref = meta.get("sender_ref")
        if not (isinstance(ref, str) and ref):
            conversation_id = meta.get("conversation_id")
            ref = conversation_refs.get(str(conversation_id)) if conversation_id else None
        if ref:
            case_sender.setdefault(_as_uuid(investigation_id), ref)

    senders = set(case_sender.values()) | set(conversation_refs.values())
    senders |= {
        ref for (ref,) in connection.execute(sa.select(preferences.c.sender_ref).distinct())
    }
    stats["senders"] = len(senders)

    owners: dict[str, UUID] = {}
    for ref in sorted(senders):
        owners[ref] = _account_user_id(connection, ref, stats)

    for ref, user_id in owners.items():
        _move_keyed_rows(
            connection,
            conversations,
            "whatsapp_conversations",
            ref,
            user_id,
            stats,
            "conversations",
        )
        _move_keyed_rows(
            connection,
            preferences,
            "whatsapp_notification_preferences",
            ref,
            user_id,
            stats,
            "preferences",
        )

    for investigation_id, owner in connection.execute(
        sa.select(investigations.c.id, investigations.c.owner_id).where(
            _whatsapp_channel(investigations)
        )
    ).all():
        if _as_uuid(investigation_id) in clickcast:
            continue
        ref = case_sender.get(_as_uuid(investigation_id))
        if ref is None:
            stats["orphans"] += 1
            logger.warning(
                "0026: WhatsApp investigation %s has no sender; left as is", investigation_id
            )
            continue
        if _as_uuid(owner) != owners[ref]:
            _record(connection, "investigations", investigation_id, owner)
            connection.execute(
                sa.update(investigations)
                .where(investigations.c.id == investigation_id)
                .values(owner_id=owners[ref])
            )
            stats["investigations_moved"] += 1

    logger.info("0026: account-owned WhatsApp backfill %s", stats)
    return stats


def upgrade() -> None:
    backfill(op.get_bind())


def downgrade() -> None:
    """Put every recorded row back under its previous owner, then drop the move log."""
    restore(op.get_bind())


def restore(connection: sa.Connection) -> None:
    if not sa.inspect(connection).has_table(MOVES):
        return
    for table_name, row_id, old_owner in connection.execute(
        sa.select(moves.c.table_name, moves.c.row_id, moves.c.old_owner_id).order_by(
            moves.c.moved_at.desc()
        )
    ).all():
        table = _TABLES.get(table_name)
        if table is not None:
            connection.execute(
                sa.update(table).where(table.c.id == row_id).values(owner_id=old_owner)
            )
    moves.drop(connection)
