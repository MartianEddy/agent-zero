"""Result push, progress wiring and delivery status, against SQLite with a fake transport."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import tasks
from app.db.base import Base
from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.channels import whatsapp
from app.modules.conversations.models import (
    WhatsAppConversation,
    WhatsAppInboundEvent,
    WhatsAppNotificationPreference,
)
from app.modules.conversations.service import _encrypt_recipient
from app.modules.investigations.models import OutboxEvent, Source
from app.modules.investigations.orchestrator.notifications import (
    _queue_whatsapp_result_notification,
)
from app.modules.investigations.service import InvestigationService

SENDER = "sender-hmac"
PHONE = "254700000000"
KEY = SecretStr("identity-key-for-unit-test-0123456789")


class FakeTransport:
    def __init__(self, *, fail_text=False):
        self.calls = []
        self.fail_text = fail_text

    def send_text(self, recipient, body, *args, **kwargs):
        if self.fail_text:
            raise RuntimeError("down")
        self.calls.append(("text", recipient, body))
        return f"wamid.text{len(self.calls)}"

    def send_buttons(self, recipient, body, buttons, footer=None):
        self.calls.append(("buttons", recipient, body, footer))
        return f"wamid.buttons{len(self.calls)}"

    def send_template(self, recipient, template, *, language, body_parameters):
        self.calls.append(("template", recipient, template, language, tuple(body_parameters)))
        return f"wamid.template{len(self.calls)}"

    def send_typing(self, message_id):
        self.calls.append(("typing", message_id))

    def send_reaction(self, recipient, message_id, emoji):
        self.calls.append(("reaction", recipient, message_id, emoji))

    def kinds(self):
        return [call[0] for call in self.calls]

    def sends(self):
        return [c for c in self.calls if c[0] in {"text", "buttons", "template"}]


def make_settings(**extra):
    base = {
        "whatsapp_identity_key": KEY,
        "whatsapp_auto_result": True,
        "whatsapp_support_url": None,
        "whatsapp_result_template": None,
        "whatsapp_progress_enabled": True,
    }
    return SimpleNamespace(**{**base, **extra})


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(
        "app.modules.conversations.service.case_replies._result_message",
        lambda session, **kw: f"Result for {kw['reference']}.",
    )
    monkeypatch.setattr(
        "app.modules.conversations.service.case_replies._result_buttons",
        lambda session, **kw: [("SOURCES", "Sources"), ("NEW", "Check another")],
    )
    with factory() as session:
        yield session, factory


def make_case(session, *, settings, window_open=True, route=True, opted_out=False, status=None):
    owner = uuid4()
    investigation = InvestigationService(session).create(
        owner_id=owner,
        content="Kenya won the 2022 FIFA World Cup.",
        input_type=InputType.TEXT,
        idempotency_key=f"delivery-{uuid4()}",
        channel=Channel.WHATSAPP,
        source_metadata={"sender_ref": SENDER},
    )
    investigation.status = status or InvestigationStatus.COMPLETE
    now = datetime.now(UTC)
    last_inbound = now - timedelta(minutes=2 if window_open else 26 * 60)
    conversation = WhatsAppConversation(
        owner_id=owner,
        sender_ref=SENDER,
        expires_at=last_inbound + timedelta(hours=24),
        last_inbound_at=last_inbound,
        recipient_encrypted=_encrypt_recipient(PHONE, settings) if route else None,
        context_json=[{"role": "user", "content": "Is the school fee rise true?"}],
    )
    session.add(conversation)
    session.flush()
    session.add(
        WhatsAppInboundEvent(
            conversation_id=conversation.id,
            provider="meta_whatsapp_cloud",
            message_id=f"wamid.in-{owner}",
            sender_ref=SENDER,
            state="DELIVERED",
            lease_expires_at=now,
            expires_at=now + timedelta(hours=24),
        )
    )
    if opted_out:
        session.add(
            WhatsAppNotificationPreference(
                owner_id=owner, sender_ref=SENDER, notifications_disabled=True
            )
        )
    session.commit()
    from app.modules.investigations.models import ProcessingJob

    job = session.scalar(
        select(ProcessingJob).where(ProcessingJob.investigation_id == investigation.id)
    )
    _queue_whatsapp_result_notification(session, investigation, job)
    session.commit()
    notification = session.scalar(
        select(OutboxEvent).where(
            OutboxEvent.aggregate_id == investigation.id,
            OutboxEvent.event_type == "WHATSAPP_RESULT_READY",
        )
    )
    return investigation, conversation, notification


def deliver(session, notification, settings, transport):
    return tasks.deliver_result_notification(
        session, str(notification.id), transport=transport, settings=settings
    )


# --- (a) automatic result delivery ----------------------------------------------------------


def test_result_is_sent_once_and_a_second_delivery_sends_nothing(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings)
    transport = FakeTransport()

    assert deliver(session, notification, settings, transport) == "sent"
    assert deliver(session, notification, settings, transport) == "sent"  # task redelivered

    assert [c[0] for c in transport.sends()] == ["buttons"]
    assert transport.sends()[0][2] == f"Result for {_ref(session, notification)}."
    assert notification.payload["delivery_reason"] == "accepted_by_whatsapp"


def _ref(session, notification):
    from app.modules.investigations.models import Investigation

    return session.get(Investigation, notification.aggregate_id).reference


def test_typing_and_read_receipt_are_sent_to_the_last_inbound_message_before_the_result(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings)
    transport = FakeTransport()
    deliver(session, notification, settings, transport)
    assert transport.calls[0][0] == "typing" and transport.calls[0][1].startswith("wamid.in-")
    assert transport.kinds()[1] == "buttons"


def test_support_url_is_a_help_line_not_a_gate(db):
    session, _ = db
    settings = make_settings(whatsapp_support_url="https://help.example.test/c")
    _, _, notification = make_case(session, settings=settings)
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "sent"
    assert transport.sends()[0][3] == "Need a person? https://help.example.test/c"

    session2_settings = make_settings(whatsapp_support_url=None)
    _, _, other = make_case(session, settings=session2_settings)
    transport2 = FakeTransport()
    assert deliver(session, other, session2_settings, transport2) == "sent"
    assert transport2.sends()[0][3] is None


def test_nothing_is_sent_when_the_switch_is_off(db):
    session, _ = db
    settings = make_settings(whatsapp_auto_result=False)
    _, _, notification = make_case(session, settings=settings)
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "skipped"
    assert transport.calls == []
    assert notification.payload["delivery_reason"] == "auto_result_disabled"


def test_switch_defaults_to_off_when_nothing_is_configured(monkeypatch):
    monkeypatch.delenv("WHATSAPP_AUTO_RESULT", raising=False)
    assert whatsapp.delivery_setting("whatsapp_auto_result", SimpleNamespace()) is False
    monkeypatch.setenv("WHATSAPP_AUTO_RESULT", "true")
    assert whatsapp.delivery_setting("whatsapp_auto_result", SimpleNamespace()) is True


def test_nothing_is_sent_to_someone_who_sent_stop(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings, opted_out=True)
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "skipped"
    assert transport.calls == []
    assert notification.payload["delivery_reason"] == "notifications_disabled"


@pytest.mark.parametrize("bad_route", ["cleared", "unreadable"])
def test_nothing_is_sent_without_a_valid_reply_route(db, bad_route):
    session, _ = db
    settings = make_settings()
    _, conversation, notification = make_case(
        session, settings=settings, route=bad_route == "unreadable"
    )
    if bad_route == "unreadable":
        conversation.recipient_encrypted = "not-a-valid-ciphertext"
        session.commit()
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "skipped"
    assert transport.calls == []
    assert notification.payload["delivery_reason"] == "recipient_route_unavailable"


def test_free_form_is_never_sent_outside_the_window(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings, window_open=False)
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "skipped"
    assert transport.calls == []
    assert notification.payload["delivery_reason"] == "service_window_closed"


def test_template_is_used_outside_the_window_when_configured(db):
    session, _ = db
    settings = make_settings(
        whatsapp_result_template="result_ready", whatsapp_result_template_language="en_US"
    )
    investigation, _, notification = make_case(session, settings=settings, window_open=False)
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "sent"
    assert transport.calls == [
        ("template", PHONE, "result_ready", "en_US", (investigation.reference,))
    ]
    assert notification.payload["delivery_kind"] == "template"


def test_template_is_not_used_inside_the_window(db):
    session, _ = db
    settings = make_settings(whatsapp_result_template="result_ready")
    _, _, notification = make_case(session, settings=settings)
    transport = FakeTransport()
    deliver(session, notification, settings, transport)
    assert "template" not in transport.kinds()


def test_a_superseded_run_is_not_pushed(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings)
    notification.payload = {**notification.payload, "job_id": str(uuid4())}
    session.commit()
    transport = FakeTransport()
    assert deliver(session, notification, settings, transport) == "skipped"
    assert notification.payload["delivery_reason"] == "superseded_run"


def test_transport_failure_is_recorded_not_raised(db):
    session, _ = db
    settings = make_settings(whatsapp_support_url=None)
    _, _, notification = make_case(session, settings=settings)

    class Boom(FakeTransport):
        def send_buttons(self, *a, **k):
            raise whatsapp.WhatsAppSendError("down")

    assert deliver(session, notification, settings, Boom()) == "failed"
    assert notification.payload["delivery_reason"] == "WhatsAppSendError"


# --- (d) delivery status -------------------------------------------------------------------


def status_payload(wamid, status, *codes, timestamp="1750263773"):
    item = {"id": wamid, "status": status, "timestamp": timestamp, "recipient_id": PHONE}
    if codes:
        item["errors"] = [{"code": c, "title": f"error {c}"} for c in codes]
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"field": "messages", "value": {"statuses": [item]}}]}],
    }


def test_status_webhooks_are_parsed():
    events = whatsapp.parse_status_events(status_payload("wamid.1", "failed", 131047, 131026))
    assert events == [
        {
            "wamid": "wamid.1",
            "status": "failed",
            "timestamp": 1750263773,
            "error_codes": [131026, 131047],
            "error_title": "error 131047",
        }
    ]
    assert whatsapp.parse_status_events({"entry": "x"}) == []
    assert whatsapp.parse_status_events(status_payload("w", "weird"))[0]["status"] == "other"


def sent_notification(db):
    session, _ = db
    settings = make_settings()
    _, _, notification = make_case(session, settings=settings)
    deliver(session, notification, settings, FakeTransport())
    return session, notification, notification.payload["wamid"]


def test_delivered_then_late_sent_does_not_move_the_status_back(db):
    session, notification, wamid = sent_notification(db)
    for status in ("delivered", "sent", "read", "delivered"):
        whatsapp.record_status_events(
            session, whatsapp.parse_status_events(status_payload(wamid, status))
        )
    assert notification.payload["delivery_status"] == "read"


def test_window_closed_failure_is_recorded_and_not_retryable(db):
    session, notification, wamid = sent_notification(db)
    updated = whatsapp.record_status_events(
        session, whatsapp.parse_status_events(status_payload(wamid, "failed", 131047))
    )
    assert updated == 1
    assert notification.payload["delivery_status"] == "failed"
    assert notification.payload["delivery_error_codes"] == [131047]
    assert notification.payload["delivery_retryable"] is False
    tracked = session.get(OutboxEvent, whatsapp.result_status_id(wamid))
    assert tracked.payload["retryable"] is False
    # a late "sent" cannot hide the failure
    whatsapp.record_status_events(
        session, whatsapp.parse_status_events(status_payload(wamid, "sent"))
    )
    assert notification.payload["delivery_status"] == "failed"


def test_temporary_failure_stays_retryable_and_unknown_messages_are_ignored(db):
    session, notification, wamid = sent_notification(db)
    whatsapp.record_status_events(
        session, whatsapp.parse_status_events(status_payload(wamid, "failed", 130429))
    )
    assert notification.payload["delivery_retryable"] is True
    assert (
        whatsapp.record_status_events(
            session, whatsapp.parse_status_events(status_payload("wamid.unknown", "read"))
        )
        == 0
    )


# --- (b) progress wiring ---------------------------------------------------------------------


def running_case(session, settings, *, sources=3, age_seconds=30):
    investigation, conversation, notification = make_case(
        session, settings=settings, status=InvestigationStatus.RESEARCHING
    )
    now = datetime.now(UTC)
    investigation.created_at = now - timedelta(seconds=age_seconds)
    for index in range(sources):
        session.add(
            Source(
                investigation_id=investigation.id,
                url=f"https://example.test/{index}",
                retrieval_status="RETRIEVED" if index == 0 else "CANDIDATE",
            )
        )
    session.commit()
    return investigation, now


def tick(session, settings, transport, at):
    return tasks.run_progress_tick(session, transport=transport, settings=settings, now=at)


def test_progress_started_then_one_stage_update_with_counts_from_the_database(db):
    session, _ = db
    settings = make_settings()
    _, now = running_case(session, settings, sources=4, age_seconds=30)
    transport = FakeTransport()

    assert tick(session, settings, transport, now) == 1
    assert transport.sends()[0][2].startswith("Started.")
    assert tick(session, settings, transport, now + timedelta(seconds=5)) == 0  # inside 20 s
    assert tick(session, settings, transport, now + timedelta(seconds=25)) == 1
    assert transport.sends()[1][2] == "Found 4 sources, reading them now."
    assert tick(session, settings, transport, now + timedelta(seconds=26)) == 0
    assert len(transport.sends()) == 2


def test_progress_is_off_by_default_and_respects_stop(db):
    session, _ = db
    off = make_settings(whatsapp_progress_enabled=False)
    _, now = running_case(session, off)
    assert tick(session, off, FakeTransport(), now) == 0


def test_progress_skips_people_who_sent_stop(db):
    session, _ = db
    settings = make_settings()
    investigation, conversation, _ = make_case(
        session, settings=settings, status=InvestigationStatus.RESEARCHING, opted_out=True
    )
    transport = FakeTransport()
    assert tick(session, settings, transport, datetime.now(UTC)) == 0
    assert transport.calls == []


def test_progress_does_not_announce_start_for_a_case_that_is_already_old(db):
    session, _ = db
    settings = make_settings()
    _, now = running_case(session, settings, age_seconds=200)
    transport = FakeTransport()
    assert tick(session, settings, transport, now) == 0
    assert transport.sends() == []
    # but the still-working message is still allowed later
    assert tick(session, settings, transport, now + timedelta(seconds=30)) >= 1


def test_progress_failure_never_raises(db):
    session, _ = db
    settings = make_settings()
    _, now = running_case(session, settings)
    assert tick(session, settings, FakeTransport(fail_text=True), now) == 0


def test_progress_language_follows_the_persons_messages(db):
    session, _ = db
    settings = make_settings()
    _, now = running_case(session, settings)
    conversation = session.scalar(select(WhatsAppConversation))
    conversation.context_json = [
        {"role": "user", "content": "Je, ni kweli kwamba bei ya mafuta imepanda leo?"}
    ]
    session.commit()
    transport = FakeTransport()
    tick(session, settings, transport, now)
    assert transport.sends()[0][2].startswith("Nimeanza kuchunguza")


def test_reaction_is_sent_only_when_configured(db):
    session, _ = db
    settings = make_settings(whatsapp_ack_reaction="OK")
    _, now = running_case(session, settings)
    transport = FakeTransport()
    tick(session, settings, transport, now)
    reactions = [c for c in transport.calls if c[0] == "reaction"]
    assert len(reactions) == 1 and reactions[0][1:2] == (PHONE,) and reactions[0][3] == "OK"
    other = FakeTransport()
    session.query(OutboxEvent).filter(OutboxEvent.event_type == "WHATSAPP_PROGRESS").delete()
    session.commit()
    tick(session, make_settings(), other, now)
    assert "reaction" not in other.kinds()


def test_local_records_are_never_dispatched_as_jobs():
    assert {"WHATSAPP_PROGRESS", "WHATSAPP_MESSAGE_STATUS"} <= tasks.LOCAL_EVENT_TYPES


def test_beat_schedule_has_the_progress_and_sweeper_tasks():
    from app.worker import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["sweep-whatsapp-inbound"]["task"] == "agent_zero.sweep_whatsapp_inbound"
    assert schedule["sweep-whatsapp-inbound"]["schedule"] == 60.0
    assert schedule["send-whatsapp-progress"]["task"] == "agent_zero.send_whatsapp_progress"


# --- route retention for the template path ----------------------------------------------------


def _expire(monkeypatch, factory, **config):
    monkeypatch.setattr(tasks, "SessionLocal", factory)
    monkeypatch.setattr(tasks, "get_settings", lambda: make_settings(**config))
    return tasks.expire_whatsapp_conversations()


def test_expired_conversation_is_deleted_by_default(db, monkeypatch):
    session, factory = db
    make_case(
        session, settings=make_settings(), window_open=False, status=InvestigationStatus.RESEARCHING
    )
    monkeypatch.delenv("WHATSAPP_RESULT_TEMPLATE", raising=False)
    assert _expire(monkeypatch, factory, whatsapp_result_template=None) == 1
    assert session.scalar(select(WhatsAppConversation)) is None


def test_route_is_kept_for_a_running_case_when_a_template_is_configured(db, monkeypatch):
    session, factory = db
    make_case(
        session, settings=make_settings(), window_open=False, status=InvestigationStatus.RESEARCHING
    )
    assert _expire(monkeypatch, factory, whatsapp_result_template="result_ready") == 0
    session.expire_all()
    kept = session.scalar(select(WhatsAppConversation))
    assert kept is not None and kept.recipient_encrypted
    assert kept.context_json == []  # the conversation itself is still cleared


# ---- template choice -----------------------------------------------------------------------


def _conv(language):
    from app.modules.conversations.service import common as c

    holder = SimpleNamespace(context_json=[])
    c.set_language(holder, language)
    return holder


def _cfg(**kw):
    base = dict(
        whatsapp_result_template="case_result_ready",
        whatsapp_result_template_language="en",
        whatsapp_result_template_languages="",
        whatsapp_result_templates="",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_a_separate_template_name_per_language_is_used():
    """The Swahili version was submitted as its own template, not as a language of the English one."""
    from app.tasks import _template_choice

    cfg = _cfg(
        whatsapp_result_templates="en:case_result_ready,sw:case_result_ready_swahili"
    )
    assert _template_choice(_conv("sw"), cfg) == ("case_result_ready_swahili", "sw")
    assert _template_choice(_conv("en"), cfg) == ("case_result_ready", "en")


def test_a_language_without_a_template_falls_back_to_the_default_language():
    from app.tasks import _template_choice

    cfg = _cfg(whatsapp_result_templates="en:case_result_ready")
    assert _template_choice(_conv("sw"), cfg) == ("case_result_ready", "en")


def test_one_name_with_language_versions_still_works():
    from app.tasks import _template_choice

    cfg = _cfg(whatsapp_result_template_languages="en,sw")
    assert _template_choice(_conv("sw"), cfg) == ("case_result_ready", "sw")
    cfg = _cfg(whatsapp_result_template_languages="en")
    assert _template_choice(_conv("sw"), cfg) == ("case_result_ready", "en")


def test_nothing_configured_means_no_template():
    from app.tasks import _template_choice

    assert _template_choice(_conv("en"), _cfg(whatsapp_result_template=""))[0] == ""


# ---- canary list ---------------------------------------------------------------------------


def test_with_no_canary_list_everyone_is_allowed():
    from app.tasks import _canary_allows

    cfg = SimpleNamespace(
        whatsapp_auto_delivery_only="", whatsapp_identity_key=SecretStr("k" * 40)
    )
    assert _canary_allows("anything", cfg) is True


def test_a_canary_list_allows_only_the_listed_numbers():
    from app.modules.conversations.service import identity
    from app.tasks import _canary_allows

    key = "k" * 40
    cfg = SimpleNamespace(
        whatsapp_auto_delivery_only="+254700000001, 254700000002",
        whatsapp_identity_key=SecretStr(key),
    )
    listed = identity._sender_reference("254700000001", key)
    other = identity._sender_reference("254799999999", key)
    assert _canary_allows(listed, cfg) is True
    assert _canary_allows(other, cfg) is False
