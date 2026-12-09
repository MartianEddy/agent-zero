"""Durable inbound handling: stored before the 200, re-driven once after a crash."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.modules.channels import whatsapp
from app.modules.conversations.models import WhatsAppInboundEvent
from app.modules.conversations.service import ConversationTurnInProgress

PHONE_ID = "123456789"
SETTINGS = SimpleNamespace(
    whatsapp_identity_key=SecretStr("identity-key-for-unit-test-0123456789"),
    whatsapp_phone_number_id=PHONE_ID,
    whatsapp_conversation_enabled=True,
)


def message(message_id="wamid.A", sender="254700000001", text="Is this true?"):
    return whatsapp.IncomingWhatsAppMessage(
        message_id=message_id,
        sender=sender,
        phone_number_id=PHONE_ID,
        message_type="text",
        text=text,
        user_id=None,
    )


@pytest.fixture
def factory(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def pending(factory, message_id="wamid.A"):
    with factory() as session:
        return session.scalar(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == whatsapp.PENDING_PROVIDER,
                WhatsAppInboundEvent.message_id == message_id,
            )
        )


class Handler:
    """Stands in for the conversation handler; counts how often a message is handled."""

    def __init__(self, fail_times=0, error=None):
        self.handled = []
        self.fail_times = fail_times
        self.error = error or RuntimeError("model unavailable")

    async def __call__(self, session, event, settings, send_message=None):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise self.error
        self.handled.append((event.message_id, event.sender, event.text))
        return True


def at(seconds):
    return datetime.now(UTC) + timedelta(seconds=seconds)


def test_event_is_stored_before_anything_is_processed(factory):
    accepted = whatsapp.store_inbound_events([message()], SETTINGS, factory)
    assert [m.message_id for m in accepted] == ["wamid.A"]
    row = pending(factory)
    assert row.state == "RECEIVED" and row.attempts == 0
    assert "254700000001" not in row.reply_text  # the sender's number is stored encrypted
    assert "Is this true?" in row.reply_text


def test_crashed_turn_is_re_driven_exactly_once(factory, monkeypatch):
    whatsapp.store_inbound_events([message()], SETTINGS, factory)  # then the process dies
    handler = Handler()
    monkeypatch.setattr(whatsapp, "_handle_message", handler)
    sent = []

    # not stale yet: 90 seconds have not passed
    assert (
        whatsapp.redrive_stale_inbound_events(
            SETTINGS, now=at(30), session_factory=factory, send=lambda *a: sent.append(a)
        )
        == 0
    )
    assert handler.handled == []

    assert (
        whatsapp.redrive_stale_inbound_events(
            SETTINGS, now=at(100), session_factory=factory, send=lambda *a: sent.append(a)
        )
        == 1
    )
    assert handler.handled == [("wamid.A", "254700000001", "Is this true?")]
    row = pending(factory)
    assert row.state == "DONE" and row.reply_text is None  # text removed once finished

    # a later sweep finds nothing to do
    assert (
        whatsapp.redrive_stale_inbound_events(
            SETTINGS, now=at(400), session_factory=factory, send=lambda *a: sent.append(a)
        )
        == 0
    )
    assert len(handler.handled) == 1 and sent == []


def test_a_message_finished_in_the_request_is_not_re_driven(factory, monkeypatch):
    accepted = whatsapp.store_inbound_events([message()], SETTINGS, factory)
    handler = Handler()
    monkeypatch.setattr(whatsapp, "_handle_message", handler)
    monkeypatch.setattr(whatsapp, "send_typing_indicator", lambda message_id: None)
    whatsapp._process_events_in_background(
        accepted, SETTINGS, session_factory=factory, send=lambda *a: None
    )
    assert pending(factory).state == "DONE"
    assert (
        whatsapp.redrive_stale_inbound_events(
            SETTINGS, now=at(500), session_factory=factory, send=lambda *a: None
        )
        == 0
    )
    assert len(handler.handled) == 1


def test_read_receipt_and_typing_are_sent_before_the_handler_runs(factory, monkeypatch):
    accepted = whatsapp.store_inbound_events([message()], SETTINGS, factory)
    order = []
    monkeypatch.setattr(
        whatsapp, "send_typing_indicator", lambda mid: order.append(("typing", mid))
    )

    async def handler(session, event, settings, send_message=None):
        order.append(("handler", event.message_id))
        return True

    monkeypatch.setattr(whatsapp, "_handle_message", handler)
    whatsapp._process_events_in_background(
        accepted, SETTINGS, session_factory=factory, send=lambda *a: None
    )
    assert order == [("typing", "wamid.A"), ("handler", "wamid.A")]


def test_failed_attempts_are_capped_then_the_person_gets_a_plain_reply(factory, monkeypatch):
    whatsapp.store_inbound_events([message()], SETTINGS, factory)
    handler = Handler(fail_times=99)
    monkeypatch.setattr(whatsapp, "_handle_message", handler)
    sent = []

    def sweep(seconds):
        return whatsapp.redrive_stale_inbound_events(
            SETTINGS, now=at(seconds), session_factory=factory, send=lambda *a: sent.append(a)
        )

    for step in (100, 300, 500):  # three real attempts, all failing
        assert sweep(step) == 1
        assert sent == []
        assert pending(factory).state == "RECEIVED"
    assert sweep(700) == 1  # cap reached: one failure reply, then stop
    assert sent == [("254700000001", whatsapp.INBOUND_FAILURE_REPLY)]
    row = pending(factory)
    assert row.state == "FAILED" and row.reply_text is None
    assert sweep(900) == 0 and len(sent) == 1


def test_a_turn_still_in_progress_does_not_use_up_an_attempt(factory, monkeypatch):
    whatsapp.store_inbound_events([message()], SETTINGS, factory)
    monkeypatch.setattr(
        whatsapp, "_handle_message", Handler(fail_times=1, error=ConversationTurnInProgress())
    )
    whatsapp.redrive_stale_inbound_events(
        SETTINGS, now=at(100), session_factory=factory, send=lambda *a: None
    )
    row = pending(factory)
    assert row.state == "RECEIVED" and row.attempts == 0


def test_same_message_id_from_two_senders_is_rejected_without_a_reply(factory, monkeypatch):
    first = message(sender="254700000001", text="first sender's claim")
    second = message(sender="254700000002", text="second sender's claim")
    accepted = whatsapp.store_inbound_events([first, second], SETTINGS, factory)
    assert [m.sender for m in accepted] == ["254700000001"]  # second never processed
    row = pending(factory)
    assert "first sender's claim" in row.reply_text
    with factory() as session:
        rows = session.scalars(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == whatsapp.PENDING_PROVIDER
            )
        ).all()
    assert len(rows) == 1


def test_duplicate_delivery_from_the_same_sender_keeps_one_row(factory):
    whatsapp.store_inbound_events([message()], SETTINGS, factory)
    again = whatsapp.store_inbound_events([message()], SETTINGS, factory)
    assert [m.message_id for m in again] == ["wamid.A"]  # handler's own receipt dedupes the reply
    with factory() as session:
        count = len(
            session.scalars(
                select(WhatsAppInboundEvent).where(
                    WhatsAppInboundEvent.provider == whatsapp.PENDING_PROVIDER
                )
            ).all()
        )
    assert count == 1


def test_identity_collision_in_the_handler_is_swallowed_with_no_reply(factory, monkeypatch):
    accepted = whatsapp.store_inbound_events([message()], SETTINGS, factory)
    monkeypatch.setattr(
        whatsapp,
        "_handle_message",
        Handler(fail_times=1, error=ValueError("WhatsApp provider event identity collision")),
    )
    monkeypatch.setattr(whatsapp, "send_typing_indicator", lambda mid: None)
    sent = []
    whatsapp._process_events_in_background(
        accepted, SETTINGS, session_factory=factory, send=lambda *a: sent.append(a)
    )
    assert sent == [] and pending(factory).state == "REJECTED"


def test_events_for_other_phone_numbers_are_not_stored(factory):
    other = whatsapp.IncomingWhatsAppMessage("wamid.Z", "254700000009", "999", "text", "hi")
    whatsapp.store_inbound_events([other], SETTINGS, factory)
    assert pending(factory, "wamid.Z") is None


def test_storage_failure_surfaces_so_the_webhook_can_answer_503(factory):
    def broken():
        raise RuntimeError("database down")

    with pytest.raises(RuntimeError):
        whatsapp.store_inbound_events([message()], SETTINGS, broken)


# --- webhook: stored before the 200 -------------------------------------------------------


def _webhook(factory, message_id="wamid.hook", fail_store=False):
    import asyncio
    import hashlib
    import hmac
    import json
    from unittest.mock import patch

    from fastapi import BackgroundTasks, HTTPException
    from starlette.requests import Request

    settings = SimpleNamespace(
        whatsapp_access_token=SecretStr("access-token"),
        whatsapp_app_secret=SecretStr("app-secret"),
        whatsapp_verify_token=SecretStr("verify-token"),
        whatsapp_identity_key=SecretStr("identity-key-for-unit-test-0123456789"),
        whatsapp_phone_number_id=PHONE_ID,
        whatsapp_conversation_enabled=True,
    )
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": PHONE_ID},
                            "messages": [
                                {
                                    "id": message_id,
                                    "from": "254700000001",
                                    "type": "text",
                                    "text": {"body": "hello"},
                                }
                            ],
                        },
                    }
                ]
            }
        ],
    }
    raw = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    request = Request(
        {"type": "http", "method": "POST", "path": "/webhook", "headers": []}, receive
    )
    tasks = BackgroundTasks()
    patches = [patch.object(whatsapp, "get_settings", return_value=settings)]
    if fail_store:
        patches.append(
            patch.object(whatsapp, "store_inbound_events", side_effect=RuntimeError("db down"))
        )
    with factory() as session:
        for p in patches:
            p.start()
        try:
            try:
                result = asyncio.run(whatsapp.receive_webhook(request, session, signature, tasks))
            except HTTPException as exc:
                return exc.status_code, tasks
        finally:
            for p in patches:
                p.stop()
    return result, tasks


def test_webhook_answers_200_only_after_the_event_is_stored(factory):
    result, tasks = _webhook(factory)
    assert result == {"status": "ok"}
    assert len(tasks.tasks) == 1
    assert pending(factory, "wamid.hook").state == "RECEIVED"  # stored, background not yet run


def test_webhook_answers_503_when_the_event_cannot_be_stored_so_meta_retries(factory):
    status, tasks = _webhook(factory, fail_store=True)
    assert status == 503
    assert tasks.tasks == []
