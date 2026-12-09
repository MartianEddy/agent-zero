"""Migration 0026: WhatsApp cases, conversations and preferences move to the sender's account."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.domain.investigation import Channel, InputType
from app.modules.accounts import models as account_models
from app.modules.conversations import models as conversation_models
from app.modules.investigations import models

PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "0026_account_owned_whatsapp_cases.py"
)
ALICE = "a" * 43
BOB = "b" * 43
EXPIRES = datetime.now(UTC) + timedelta(days=1)


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("migration_0026", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.shared = models.User(external_subject="whatsapp-shared")
        db.add(db.shared)
        db.commit()
        yield db


def _case(db, owner, channel, metadata):
    case = models.Investigation(
        reference=uuid4().hex[:12].upper(),
        owner_id=owner.id,
        channel=channel,
        input_type=InputType.TEXT,
    )
    db.add(case)
    db.flush()
    if metadata is not None:
        db.add(
            models.Submission(
                investigation_id=case.id,
                channel=channel,
                input_type=InputType.TEXT,
                original_text="x",
                source_metadata=metadata,
            )
        )
    db.commit()
    return case


def _conversation(db, ref):
    row = conversation_models.WhatsAppConversation(
        owner_id=db.shared.id, sender_ref=ref, expires_at=EXPIRES
    )
    db.add(row)
    db.commit()
    return row


def _run(migration, db):
    db.commit()
    with db.get_bind().begin() as connection:
        return migration.backfill(connection)


def _owner(db, row):
    db.expire_all()
    return db.get(type(row), row.id).owner_id


def _account_for(db, ref):
    return db.scalar(
        select(account_models.Account)
        .join(account_models.AccountIdentity)
        .where(account_models.AccountIdentity.identity_ref == ref)
    )


def test_each_sender_gets_own_account_and_owner(migration, session):
    a_case = _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": ALICE})
    b_case = _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": BOB})
    a_conv, b_conv = _conversation(session, ALICE), _conversation(session, BOB)
    pref = conversation_models.WhatsAppNotificationPreference(
        owner_id=session.shared.id, sender_ref=ALICE, notifications_disabled=True
    )
    session.add(pref)

    stats = _run(migration, session)

    alice, bob = _account_for(session, ALICE), _account_for(session, BOB)
    assert alice.user_id != bob.user_id
    assert _owner(session, a_case) == alice.user_id
    assert _owner(session, b_case) == bob.user_id
    assert _owner(session, a_conv) == alice.user_id
    assert _owner(session, b_conv) == bob.user_id
    assert _owner(session, pref) == alice.user_id
    user = session.get(models.User, alice.user_id)
    assert user.external_subject == f"account:{alice.id}"
    kinds = session.scalars(select(account_models.AccountIdentity.kind)).all()
    assert set(kinds) == {"bsuid"}
    assert stats["accounts_created"] == 2
    assert stats["investigations_moved"] == 2
    assert stats["conversations_moved"] == 2
    assert stats["preferences_moved"] == 1


def test_existing_account_is_reused(migration, session):
    user = models.User(external_subject="account:existing")
    session.add(user)
    session.flush()
    account = account_models.Account(user_id=user.id)
    session.add(account)
    session.flush()
    session.add(
        account_models.AccountIdentity(account_id=account.id, identity_ref=ALICE, kind="phone")
    )
    case = _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": ALICE})
    conv = _conversation(session, ALICE)

    stats = _run(migration, session)

    assert session.scalar(select(func.count()).select_from(account_models.Account)) == 1
    assert session.scalar(select(func.count()).select_from(account_models.AccountIdentity)) == 1
    assert _owner(session, case) == user.id
    assert _owner(session, conv) == user.id
    assert stats["accounts_created"] == 0
    assert stats["accounts_reused"] == 1


def test_case_resolved_only_through_conversation_id(migration, session):
    conv = _conversation(session, ALICE)
    case = _case(session, session.shared, Channel.WHATSAPP, {"conversation_id": str(conv.id)})

    _run(migration, session)

    assert _owner(session, case) == _account_for(session, ALICE).user_id


def test_web_cases_untouched(migration, session):
    web_owner = models.User(external_subject="web-user")
    session.add(web_owner)
    session.flush()
    web_case = _case(session, web_owner, Channel.WEB, {"sender_ref": ALICE})
    _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": ALICE})

    _run(migration, session)

    assert _owner(session, web_case) == web_owner.id


def test_second_run_changes_nothing(migration, session):
    _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": ALICE})
    _conversation(session, BOB)
    _run(migration, session)

    def snapshot():
        session.expire_all()
        return (
            sorted(map(tuple, session.execute(select(models.User.id)).all())),
            sorted(map(tuple, session.execute(select(account_models.Account.id)).all())),
            sorted(
                map(
                    tuple,
                    session.execute(select(models.Investigation.id, models.Investigation.owner_id)),
                )
            ),
        )

    before = snapshot()
    stats = _run(migration, session)

    assert snapshot() == before
    assert stats["accounts_created"] == 0
    assert stats["investigations_moved"] == 0
    assert stats["conversations_moved"] == 0


def test_orphan_left_untouched(migration, session):
    no_meta = _case(session, session.shared, Channel.WHATSAPP, None)
    unknown_conv = _case(
        session, session.shared, Channel.WHATSAPP, {"conversation_id": str(uuid4())}
    )

    stats = _run(migration, session)

    assert _owner(session, no_meta) == session.shared.id
    assert _owner(session, unknown_conv) == session.shared.id
    assert stats["orphans"] == 2
    assert session.scalar(select(func.count()).select_from(models.Investigation)) == 2


def test_unique_owner_sender_constraint_never_violated(migration, session):
    # The account already owns a conversation for this sender (made by new code), and a legacy
    # row for the same sender still sits under the shared owner. It must be skipped, not collide.
    user = models.User(external_subject="account:existing")
    session.add(user)
    session.flush()
    account = account_models.Account(user_id=user.id)
    session.add(account)
    session.flush()
    session.add(
        account_models.AccountIdentity(account_id=account.id, identity_ref=ALICE, kind="bsuid")
    )
    new_row = conversation_models.WhatsAppConversation(
        owner_id=user.id, sender_ref=ALICE, expires_at=EXPIRES
    )
    session.add(new_row)
    legacy = _conversation(session, ALICE)

    stats = _run(migration, session)

    assert stats["conversations_skipped"] == 1
    assert _owner(session, legacy) == session.shared.id
    assert _owner(session, new_row) == user.id
    pairs = session.execute(
        select(
            conversation_models.WhatsAppConversation.owner_id,
            conversation_models.WhatsAppConversation.sender_ref,
        )
    ).all()
    assert len(pairs) == len(set(pairs))


def test_clickcast_cases_are_never_moved(migration, session):
    clickcast = _case(
        session, session.shared, Channel.WHATSAPP, {"platform": "clickcast", "sender_ref": ALICE}
    )
    meta = _case(
        session,
        session.shared,
        Channel.WHATSAPP,
        {"platform": "meta_cloud_api", "sender_ref": ALICE},
    )

    stats = _run(migration, session)

    assert _owner(session, clickcast) == session.shared.id
    assert _owner(session, meta) == _account_for(session, ALICE).user_id
    assert stats["investigations_moved"] == 1 and stats["orphans"] == 0


def test_duplicate_conversation_keeps_the_fresher_delivery_window(migration, session):
    user = models.User(external_subject="account:existing")
    session.add(user)
    session.flush()
    account = account_models.Account(user_id=user.id)
    session.add(account)
    session.flush()
    session.add(
        account_models.AccountIdentity(account_id=account.id, identity_ref=ALICE, kind="bsuid")
    )
    old = datetime.now(UTC) - timedelta(days=3)
    fresh = datetime.now(UTC)
    target = conversation_models.WhatsAppConversation(
        owner_id=user.id,
        sender_ref=ALICE,
        expires_at=EXPIRES,
        last_inbound_at=old,
        recipient_encrypted="old-route",
    )
    session.add(target)
    legacy = _conversation(session, ALICE)
    legacy.last_inbound_at = fresh
    legacy.recipient_encrypted = "new-route"
    session.commit()

    _run(migration, session)

    session.expire_all()
    refreshed = session.get(conversation_models.WhatsAppConversation, target.id)
    assert refreshed.recipient_encrypted == "new-route"
    assert refreshed.last_inbound_at.replace(tzinfo=UTC) == fresh


def test_an_opt_out_on_either_preference_row_wins(migration, session):
    user = models.User(external_subject="account:existing")
    session.add(user)
    session.flush()
    account = account_models.Account(user_id=user.id)
    session.add(account)
    session.flush()
    session.add(
        account_models.AccountIdentity(account_id=account.id, identity_ref=ALICE, kind="bsuid")
    )
    target = conversation_models.WhatsAppNotificationPreference(
        owner_id=user.id, sender_ref=ALICE, notifications_disabled=False
    )
    legacy = conversation_models.WhatsAppNotificationPreference(
        owner_id=session.shared.id, sender_ref=ALICE, notifications_disabled=True
    )
    session.add_all([target, legacy])
    session.commit()

    _run(migration, session)

    session.expire_all()
    assert session.get(
        conversation_models.WhatsAppNotificationPreference, target.id
    ).notifications_disabled


def test_restore_puts_every_moved_row_back(migration, session):
    case = _case(session, session.shared, Channel.WHATSAPP, {"sender_ref": ALICE})
    conversation = _conversation(session, ALICE)
    _run(migration, session)
    assert _owner(session, case) != session.shared.id

    with session.get_bind().begin() as connection:
        migration.restore(connection)

    assert _owner(session, case) == session.shared.id
    assert _owner(session, conversation) == session.shared.id
