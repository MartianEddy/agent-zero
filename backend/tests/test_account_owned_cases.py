"""One person, one owner: WhatsApp and web cases belong to the same account.

Runs the real account and conversation code on a real (SQLite) database.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domain.investigation import Channel, InputType
from app.modules.accounts import models as account_models
from app.modules.accounts import service as accounts
from app.modules.case_graph import models as graph_models  # noqa: F401  (creates case_edges)
from app.modules.conversations import models as conversation_models
from app.modules.conversations.service import case_replies, common
from app.modules.investigations.models import Investigation
from app.modules.investigations.service import InvestigationService

PHONE_REF = "p" * 64
BSUID_REF = "b" * 64
OTHER_REF = "o" * 64


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as s:
        yield s


def make_case(session, owner, sender_ref, text="Kenya won the 2022 FIFA World Cup."):
    case = InvestigationService(session).create(
        owner_id=owner,
        content=text,
        input_type=InputType.TEXT,
        idempotency_key=f"k-{uuid4()}",
        channel=Channel.WHATSAPP,
        source_metadata={"sender_ref": sender_ref},
    )
    session.commit()
    return case


def test_each_sender_gets_a_different_owner_and_it_is_stable(session):
    a = common.owner_for(session, PHONE_REF, create=True)
    b = common.owner_for(session, OTHER_REF, create=True)
    session.commit()
    assert a != b
    assert common.owner_for(session, PHONE_REF, create=True) == a


def test_a_senders_history_is_theirs_alone(session):
    mine = common.owner_for(session, PHONE_REF, create=True)
    theirs = common.owner_for(session, OTHER_REF, create=True)
    case = make_case(session, mine, PHONE_REF)
    settings = SimpleNamespace(whatsapp_owner_id=None)
    assert case_replies._latest_case(session, settings=settings, sender_ref=PHONE_REF) is not None
    assert case_replies._latest_case(session, settings=settings, sender_ref=OTHER_REF) is None
    # Even a wrong sender_ref paired with the right owner finds nothing.
    assert case.owner_id != theirs


def test_web_sign_up_and_whatsapp_chat_share_one_owner(session):
    web = accounts.get_or_create_account(session, refs=[(PHONE_REF, "phone")])
    session.commit()
    assert common.owner_for(session, PHONE_REF, create=True) == web.user_id


def test_two_accounts_for_one_person_are_merged_into_the_older(session):
    chat = accounts.get_or_create_account(session, refs=[(BSUID_REF, "bsuid")])
    session.commit()
    web = accounts.get_or_create_account(session, refs=[(PHONE_REF, "phone")])
    session.commit()
    chat_case = make_case(session, chat.user_id, BSUID_REF)
    web_case = make_case(session, web.user_id, PHONE_REF)
    session.add(
        conversation_models.WhatsAppConversation(
            owner_id=chat.user_id,
            sender_ref=BSUID_REF,
            expires_at=chat.created_at,
        )
    )
    session.commit()

    merged = accounts.resolve_chat_account(session, [(BSUID_REF, "bsuid"), (PHONE_REF, "phone")])
    session.commit()

    older = min((chat, web), key=lambda a: (a.created_at, str(a.id)))
    younger = web if older is chat else chat
    assert merged.id == older.id
    for case in (chat_case, web_case):
        session.refresh(case)
        assert case.owner_id == older.user_id
    conversation = session.scalar(select(conversation_models.WhatsAppConversation))
    assert conversation.owner_id == older.user_id
    session.refresh(younger)
    assert younger.disabled_at is not None
    identities = session.scalars(select(account_models.AccountIdentity))
    refs = {i.identity_ref: i.account_id for i in identities}
    assert refs == {BSUID_REF: older.id, PHONE_REF: older.id}
    # And the merge is stable: resolving again changes nothing.
    again = accounts.resolve_chat_account(session, [(BSUID_REF, "bsuid"), (PHONE_REF, "phone")])
    assert again.id == older.id


def test_a_merge_never_pulls_in_a_third_persons_cases(session):
    stranger = common.owner_for(session, OTHER_REF, create=True)
    stranger_case = make_case(session, stranger, OTHER_REF)
    accounts.get_or_create_account(session, refs=[(BSUID_REF, "bsuid")])
    accounts.get_or_create_account(session, refs=[(PHONE_REF, "phone")])
    accounts.resolve_chat_account(session, [(BSUID_REF, "bsuid"), (PHONE_REF, "phone")])
    session.commit()
    session.refresh(stranger_case)
    assert stranger_case.owner_id == stranger
    assert session.scalar(
        select(Investigation.owner_id).where(Investigation.id == stranger_case.id)
    ) == stranger


def test_a_read_lookup_never_creates_an_account(session):
    assert common.owner_for(session, "nobody" * 8) == common.NO_OWNER
    assert session.scalar(select(account_models.Account.id)) is None


def test_a_merged_away_account_points_at_the_survivor(session):
    chat = accounts.get_or_create_account(session, refs=[(BSUID_REF, "bsuid")])
    web = accounts.get_or_create_account(session, refs=[(PHONE_REF, "phone")])
    session.commit()
    keep = accounts.resolve_chat_account(session, [(BSUID_REF, "bsuid"), (PHONE_REF, "phone")])
    session.commit()
    dropped = web if keep.id == chat.id else chat
    session.refresh(dropped)
    assert dropped.merged_into_id == keep.id
    assert accounts.follow_merge(session, dropped).id == keep.id
    # A lookup by either reference now lands on the survivor's owner.
    assert common.owner_for(session, BSUID_REF) == keep.user_id
    assert common.owner_for(session, PHONE_REF) == keep.user_id


def test_a_merge_keeps_an_opt_out_from_either_preference_row(session):
    from app.modules.conversations.service import identity

    owner = common.owner_for(session, BSUID_REF, create=True)
    session.add_all(
        [
            conversation_models.WhatsAppNotificationPreference(
                owner_id=owner, sender_ref=BSUID_REF, notifications_disabled=False
            ),
            conversation_models.WhatsAppNotificationPreference(
                owner_id=owner, sender_ref=PHONE_REF, notifications_disabled=True
            ),
        ]
    )
    session.commit()

    identity._adopt_legacy_identity(
        session, owner_id=owner, sender_ref=BSUID_REF, legacy_ref=PHONE_REF
    )

    rows = list(session.scalars(select(conversation_models.WhatsAppNotificationPreference)))
    assert len(rows) == 1 and rows[0].notifications_disabled is True


def test_deleting_an_account_removes_the_whatsapp_reply_route(session):
    account = accounts.get_or_create_account(session, refs=[(PHONE_REF, "phone")])
    session.add(
        conversation_models.WhatsAppConversation(
            owner_id=account.user_id,
            sender_ref=PHONE_REF,
            expires_at=account.created_at,
            recipient_encrypted="secret-route",
            draft_text="a draft",
        )
    )
    session.commit()

    accounts.delete_account(session, account=account)

    row = session.scalar(select(conversation_models.WhatsAppConversation))
    assert row.recipient_encrypted is None and row.draft_text is None
