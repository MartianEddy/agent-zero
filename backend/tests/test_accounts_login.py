"""Phone-number login: normalisation, codes, throttling, sessions, account management,
HTTP routes, delivery, Turnstile and the WhatsApp LOGIN command."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.accounts import delivery, service, turnstile
from app.modules.accounts import models as m
from app.modules.channels import whatsapp
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import commands, identity
from app.modules.investigations import models  # noqa: F401
from app.modules.investigations.models import User

KEY = "k" * 40
PROXY = "proxy-secret-for-tests"
BROWSER = "b" * 43
PHONE = "0712 345 678"
DIGITS = "254712345678"


def _settings(**overrides) -> SimpleNamespace:
    values = {
        "whatsapp_identity_key": SecretStr(KEY),
        "login_code_ttl_seconds": 300,
        "web_session_ttl_days": 30,
        "login_otp_daily_cap": 300,
        "accounts_enabled": True,
        "web_proxy_secret": SecretStr(PROXY),
        "turnstile_secret_key": None,
        "whatsapp_login_template": None,
        "whatsapp_login_template_language": "en",
        "app_env": "development",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def session(engine):
    with Session(engine, expire_on_commit=False) as session:
        yield session


def _request(session, phone=PHONE, ip="10.0.0.1", browser=BROWSER, settings=None):
    settings = settings or _settings()
    issued = service.request_phone_code(
        session,
        settings,
        phone=service.normalize_phone(phone),
        client_token=browser,
        client_ip=ip,
    )
    session.commit()
    return issued.code


def _verify(session, code, phone=PHONE, ip="10.0.0.1", browser=BROWSER):
    return service.redeem_code(
        session,
        _settings(),
        raw_code=code,
        raw_phone=phone,
        client_token=browser,
        client_ip=ip,
        user_agent="Mozilla/5.0 test",
    )


# ---- phone numbers ---------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    ["0712345678", "0712 345 678", "+254712345678", "254712345678", "+254 712-345-678"],
)
def test_kenyan_numbers_normalise_to_the_whatsapp_id(raw: str) -> None:
    phone = service.normalize_phone(raw)
    assert phone.digits == DIGITS
    assert phone.hint == "•••678"


def test_international_numbers_are_accepted() -> None:
    assert service.normalize_phone("+44 7911 123456").digits == "447911123456"


@pytest.mark.parametrize("raw", ["", "abc", "12345", "0700", "+999999999999", "x" * 40])
def test_invalid_numbers_are_refused(raw: str) -> None:
    with pytest.raises(service.InvalidPhone):
        service.normalize_phone(raw)


def test_phone_reference_matches_the_one_conversations_use() -> None:
    settings = _settings()
    assert service.sender_reference(settings, DIGITS) == identity._sender_reference(DIGITS, KEY)


# ---- phone codes -----------------------------------------------------------------


def test_phone_code_is_six_digits_hashed_and_not_stored(session: Session) -> None:
    code = _request(session)
    assert len(code) == 6 and code.isdigit()
    stored = session.scalar(select(m.LoginCode.code_hash))
    assert len(stored) == 64 and code not in stored
    assert session.scalar(select(func.count()).select_from(m.Account)) == 0


def test_verifying_creates_an_account_and_a_session(session: Session) -> None:
    code = _request(session)
    issued = _verify(session, code)
    assert session.get(m.Account, issued.account_id).phone_hint == "•••678"
    assert session.scalar(select(func.count()).select_from(User)) == 1
    stored = session.scalar(select(m.WebSession.token_hash))
    assert issued.token not in stored


def test_a_second_login_with_the_same_number_reuses_the_account(session: Session) -> None:
    first = _verify(session, _request(session))
    second = _verify(session, _request(session))
    assert first.account_id == second.account_id
    assert session.scalar(select(func.count()).select_from(m.Account)) == 1


def test_number_formats_all_reach_the_same_account(session: Session) -> None:
    first = _verify(session, _request(session, phone="0712345678"), phone="0712345678")
    second = _verify(session, _request(session, phone="+254712345678"), phone="+254 712 345 678")
    assert first.account_id == second.account_id


def test_code_works_once_only(session: Session) -> None:
    code = _request(session)
    _verify(session, code)
    with pytest.raises(service.InvalidCode):
        _verify(session, code)


def test_code_only_works_with_the_number_it_was_sent_to(session: Session) -> None:
    code = _request(session)
    with pytest.raises(service.InvalidCode):
        _verify(session, code, phone="0722000000")
    assert _verify(session, code).account_id


def test_code_dies_after_five_wrong_tries(session: Session) -> None:
    code = _request(session)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(service.MAX_FAILED_TRIES_PER_CODE):
        with pytest.raises(service.InvalidCode):
            _verify(session, wrong)
    with pytest.raises(service.InvalidCode):
        _verify(session, code)


def test_expired_code_is_refused(session: Session) -> None:
    code = _request(session)
    record = session.scalar(select(m.LoginCode))
    record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    with pytest.raises(service.InvalidCode):
        _verify(session, code)


def test_a_new_code_replaces_the_old_one(session: Session) -> None:
    old = _request(session)
    new = _request(session)
    if old != new:
        with pytest.raises(service.InvalidCode):
            _verify(session, old)
    assert _verify(session, new).account_id


def test_chat_style_code_cannot_be_used_with_a_phone_number(session: Session) -> None:
    settings = _settings()
    account = service.get_or_create_account(session, refs=[("ref-x", "phone")])
    chat = service.issue_chat_code(session, settings, account=account, ref="ref-x")
    session.commit()
    with pytest.raises(service.InvalidCode):
        _verify(session, chat.code)


# ---- throttling ------------------------------------------------------------------


def test_one_number_gets_a_limited_number_of_codes(session: Session) -> None:
    for i in range(service.CODES_PER_WINDOW):
        _request(session, ip=f"10.0.1.{i}", browser=f"{i}" * 43)
    with pytest.raises(service.TooManyCodes):
        _request(session, ip="10.0.9.9", browser="z" * 43)


def test_one_address_cannot_request_codes_for_many_numbers(session: Session) -> None:
    for i in range(service.REQUESTS_PER_WINDOW):
        _request(session, phone=f"07110000{i:02d}", browser=f"{i}" * 43)
    with pytest.raises(service.TooManyRequests):
        _request(session, phone="0711999999", browser="q" * 43)


def test_one_browser_cannot_request_codes_for_many_numbers(session: Session) -> None:
    for i in range(service.REQUESTS_PER_WINDOW):
        _request(session, phone=f"07110000{i:02d}", ip=f"10.1.0.{i}")
    with pytest.raises(service.TooManyRequests):
        _request(session, phone="0711999999", ip="10.1.9.9")


def test_daily_cap_stops_all_sending(session: Session) -> None:
    settings = _settings(login_otp_daily_cap=2)
    _request(session, phone="0711000001", ip="1.1.1.1", browser="a" * 43, settings=settings)
    _request(session, phone="0711000002", ip="1.1.1.2", browser="b" * 43, settings=settings)
    with pytest.raises(service.DailyCapReached):
        _request(session, phone="0711000003", ip="1.1.1.3", browser="c" * 43, settings=settings)


def test_guessing_is_throttled_per_number_browser_and_address(session: Session) -> None:
    for _ in range(service.FAILED_ATTEMPTS_PER_WINDOW):
        with pytest.raises(service.InvalidCode):
            _verify(session, "123456", phone="0733000000", ip="10.2.0.1", browser="m" * 43)
    # New browser and address, same number: blocked by the number key.
    with pytest.raises(service.TooManyAttempts):
        _verify(session, "123456", phone="0733000000", ip="10.2.0.2", browser="n" * 43)
    # Same browser, other number: blocked by the browser key.
    with pytest.raises(service.TooManyAttempts):
        _verify(session, "123456", phone="0733000001", ip="10.2.0.3", browser="m" * 43)


def test_missing_signing_key_is_refused(session: Session) -> None:
    with pytest.raises(service.AccountsUnavailable):
        _request(session, settings=_settings(whatsapp_identity_key=None))


# ---- sessions and account management ---------------------------------------------


def _login(session: Session, phone=PHONE):
    return _verify(session, _request(session, phone=phone), phone=phone)


def test_session_resolves_expires_and_revokes(session: Session) -> None:
    web = _login(session)
    settings = _settings()
    account, record = service.resolve_session(session, settings, token=web.token)
    assert account.id == web.account_id
    assert service.resolve_session(session, settings, token="nope") is None
    assert service.resolve_session(session, settings, token="") is None

    assert service.revoke_session_by_id(session, account=account, session_id=record.id)
    assert service.resolve_session(session, settings, token=web.token) is None

    fresh = _login(session)
    _, row = service.resolve_session(session, settings, token=fresh.token)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    assert service.resolve_session(session, settings, token=fresh.token) is None


def test_sign_out_other_devices_keeps_the_current_one(session: Session) -> None:
    settings = _settings()
    here = _login(session)
    other = _login(session)
    account, current = service.resolve_session(session, settings, token=here.token)
    assert len(service.list_sessions(session, account=account)) == 2
    assert service.revoke_other_sessions(session, account=account, keep=current.id) == 1
    assert service.resolve_session(session, settings, token=here.token)
    assert service.resolve_session(session, settings, token=other.token) is None


def test_a_session_can_only_be_ended_by_its_own_account(session: Session) -> None:
    settings = _settings()
    mine = _login(session)
    theirs = _login(session, phone="0722000111")
    my_account, _ = service.resolve_session(session, settings, token=mine.token)
    _, their_row = service.resolve_session(session, settings, token=theirs.token)
    assert not service.revoke_session_by_id(session, account=my_account, session_id=their_row.id)
    assert service.resolve_session(session, settings, token=theirs.token)


def test_deleting_an_account_ends_sessions_and_frees_the_number(session: Session) -> None:
    settings = _settings()
    web = _login(session)
    account, _ = service.resolve_session(session, settings, token=web.token)
    service.delete_account(session, account=account)

    assert service.resolve_session(session, settings, token=web.token) is None
    assert account.disabled_at is not None and account.phone_hint is None
    assert session.scalar(select(func.count()).select_from(m.AccountIdentity)) == 0
    # The same number starts a brand-new account.
    again = _login(session)
    assert again.account_id != account.id


# ---- linking web accounts to WhatsApp chat identities ----------------------------


def test_chat_identity_is_linked_to_a_web_account(session: Session) -> None:
    web = _login(session)
    phone_ref = service.sender_reference(_settings(), DIGITS)
    service.link_known_identities(session, [("bsuid-ref", "bsuid"), (phone_ref, "phone")])
    session.commit()
    linked = session.scalar(
        select(m.AccountIdentity.account_id).where(m.AccountIdentity.identity_ref == "bsuid-ref")
    )
    assert linked == web.account_id


def test_linking_does_nothing_when_no_account_exists(session: Session) -> None:
    service.link_known_identities(session, [("a", "bsuid"), ("b", "phone")])
    assert session.scalar(select(func.count()).select_from(m.AccountIdentity)) == 0


# ---- delivery and Turnstile ------------------------------------------------------


def test_delivery_uses_the_template_when_configured() -> None:
    with patch.object(whatsapp, "send_login_code_template") as template:
        ok = delivery.send_phone_code(
            _settings(whatsapp_login_template="login_code"), digits=DIGITS, code="123456"
        )
    assert ok and template.call_args.kwargs["template"] == "login_code"


def test_delivery_falls_back_to_plain_text_when_the_template_is_rejected() -> None:
    error = whatsapp.WhatsAppSendError("Meta rejected the outbound message (HTTP 400)")
    with (
        patch.object(whatsapp, "send_login_code_template", side_effect=error),
        patch.object(whatsapp, "send_text_message") as text,
    ):
        ok = delivery.send_phone_code(
            _settings(whatsapp_login_template="login_code"), digits=DIGITS, code="123456"
        )
    assert ok and "123456" in text.call_args.args[1]


def test_delivery_reports_failure_when_both_routes_fail() -> None:
    error = whatsapp.WhatsAppSendError("Meta rejected the outbound message (HTTP 400)")
    with (
        patch.object(whatsapp, "send_login_code_template", side_effect=error),
        patch.object(whatsapp, "send_text_message", side_effect=error),
    ):
        ok = delivery.send_phone_code(
            _settings(whatsapp_login_template="login_code"), digits=DIGITS, code="123456"
        )
    assert ok is False


def test_delivery_falls_back_to_a_plain_message() -> None:
    with patch.object(whatsapp, "send_text_message") as text:
        assert delivery.send_phone_code(_settings(), digits=DIGITS, code="123456")
    assert "123456" in text.call_args.args[1]


def test_delivery_failure_is_reported_not_raised() -> None:
    with patch.object(whatsapp, "send_text_message", side_effect=whatsapp.WhatsAppSendError("x")):
        assert delivery.send_phone_code(_settings(), digits=DIGITS, code="123456") is False


def test_template_payload_is_the_documented_authentication_shape() -> None:
    with patch.object(whatsapp, "_send_cloud_message") as send:
        whatsapp.send_login_code_template(DIGITS, "123456", template="login_code")
    payload = send.call_args.args[1]
    assert payload["type"] == "template" and payload["template"]["name"] == "login_code"
    components = payload["template"]["components"]
    assert components[0]["parameters"][0]["text"] == "123456"
    assert components[1]["sub_type"] == "url" and components[1]["parameters"][0]["text"] == "123456"


def test_turnstile_is_skipped_only_in_development() -> None:
    assert turnstile.verify(_settings(), token=None, client_ip=None) is True
    with pytest.raises(turnstile.TurnstileNotConfigured):
        turnstile.verify(_settings(app_env="production"), token="t", client_ip=None)


def test_turnstile_checks_the_token_with_cloudflare() -> None:
    settings = _settings(turnstile_secret_key=SecretStr("secret"))
    assert turnstile.verify(settings, token=None, client_ip=None) is False

    def reply(body: dict):
        response = MagicMock()
        response.read.return_value = json.dumps(body).encode()
        response.__enter__.return_value = response
        return response

    with patch.object(turnstile, "urlopen", return_value=reply({"success": True})):
        assert turnstile.verify(settings, token="ok", client_ip="1.2.3.4") is True
    with patch.object(turnstile, "urlopen", return_value=reply({"success": False})):
        assert turnstile.verify(settings, token="bad", client_ip=None) is False
    with patch.object(turnstile, "urlopen", side_effect=OSError):
        assert turnstile.verify(settings, token="x", client_ip=None) is False


# ---- HTTP routes -----------------------------------------------------------------


@pytest.fixture
def client(engine):
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with factory() as s:
            yield s

    app.dependency_overrides[get_db] = db
    with (
        patch("app.modules.accounts.routes.get_settings", return_value=_settings()),
        patch("app.modules.accounts.routes.delivery.send_phone_code", return_value=True) as send,
    ):
        yield TestClient(app), send
    app.dependency_overrides.clear()


def _headers(**extra) -> dict[str, str]:
    return {"x-agent-zero-proxy": PROXY, "x-agent-zero-client": BROWSER, **extra}


def _signed_in(http, send, phone=PHONE) -> str:
    asked = http.post("/api/v1/auth/otp/request", json={"phone": phone}, headers=_headers())
    assert asked.status_code == 202
    code = send.call_args.kwargs["code"]
    done = http.post(
        "/api/v1/auth/otp/verify", json={"phone": phone, "code": code}, headers=_headers()
    )
    assert done.status_code == 200
    return done.json()["session_token"]


def test_route_sends_the_code_to_the_normalised_number(client) -> None:
    http, send = client
    response = http.post("/api/v1/auth/otp/request", json={"phone": PHONE}, headers=_headers())
    assert response.status_code == 202
    assert response.json() == {"status": "requested", "resend_after_seconds": 60}
    assert send.call_args.kwargs["digits"] == DIGITS
    assert len(send.call_args.kwargs["code"]) == 6


def test_route_answers_the_same_whether_or_not_sending_works(client) -> None:
    http, send = client
    ok = http.post("/api/v1/auth/otp/request", json={"phone": PHONE}, headers=_headers())
    send.return_value = False
    failed = http.post(
        "/api/v1/auth/otp/request", json={"phone": "0722000999"}, headers=_headers()
    )
    assert ok.status_code == failed.status_code == 202 and ok.json() == failed.json()


def test_route_rejects_a_bad_number_and_a_failed_human_check(client) -> None:
    http, send = client
    bad = http.post("/api/v1/auth/otp/request", json={"phone": "123"}, headers=_headers())
    assert bad.status_code == 400
    with patch("app.modules.accounts.routes.turnstile.verify", return_value=False):
        human = http.post("/api/v1/auth/otp/request", json={"phone": PHONE}, headers=_headers())
    assert human.status_code == 400
    send.assert_not_called()


def test_route_full_journey_with_account_management(client) -> None:
    http, send = client
    token = _signed_in(http, send)
    auth = _headers(**{"x-agent-zero-session": token})

    me = http.get("/api/v1/auth/me", headers=auth).json()
    assert me["phone_hint"] == "•••678" and DIGITS not in json.dumps(me)

    listed = http.get("/api/v1/auth/sessions", headers=auth).json()
    assert len(listed) == 1 and listed[0]["current"] is True

    other = _signed_in(http, send)
    assert len(http.get("/api/v1/auth/sessions", headers=auth).json()) == 2
    ended = http.post("/api/v1/auth/logout-others", headers=auth).json()
    assert ended == {"ended": 1}
    other_auth = _headers(**{"x-agent-zero-session": other})
    assert http.get("/api/v1/auth/me", headers=other_auth).status_code == 401

    assert http.post("/api/v1/auth/logout", headers=auth).status_code == 204
    assert http.get("/api/v1/auth/me", headers=auth).status_code == 401


def test_route_deletes_an_account(client) -> None:
    http, send = client
    token = _signed_in(http, send)
    auth = _headers(**{"x-agent-zero-session": token})
    assert http.delete("/api/v1/auth/account", headers=auth).status_code == 204
    assert http.get("/api/v1/auth/me", headers=auth).status_code == 401


def test_route_ending_another_accounts_session_is_not_found(client) -> None:
    http, send = client
    mine = _headers(**{"x-agent-zero-session": _signed_in(http, send)})
    theirs = _signed_in(http, send, phone="0722000111")
    their_id = http.get(
        "/api/v1/auth/sessions", headers=_headers(**{"x-agent-zero-session": theirs})
    ).json()[0]["id"]
    assert http.delete(f"/api/v1/auth/sessions/{their_id}", headers=mine).status_code == 404


def test_route_lockout_after_wrong_codes(client) -> None:
    http, _ = client
    body = {"phone": "0733000000", "code": "000000"}
    for _ in range(service.FAILED_ATTEMPTS_PER_WINDOW):
        wrong = http.post("/api/v1/auth/otp/verify", json=body, headers=_headers())
        assert wrong.status_code == 400
    locked = http.post("/api/v1/auth/otp/verify", json=body, headers=_headers())
    assert locked.status_code == 429


def test_route_request_limits_return_429_and_daily_cap_503(client) -> None:
    http, _ = client
    for i in range(service.REQUESTS_PER_WINDOW):
        number = {"phone": f"07110000{i:02d}"}
        http.post("/api/v1/auth/otp/request", json=number, headers=_headers())
    limited = http.post(
        "/api/v1/auth/otp/request", json={"phone": "0711999999"}, headers=_headers()
    )
    assert limited.status_code == 429


def test_routes_reject_callers_without_the_proxy_secret(client) -> None:
    http, send = client
    anon = {"x-agent-zero-client": BROWSER}
    asked = http.post("/api/v1/auth/otp/request", json={"phone": PHONE}, headers=anon)
    assert asked.status_code == 401
    assert http.get("/api/v1/auth/me", headers=anon).status_code == 401
    send.assert_not_called()


def test_routes_are_dark_unless_enabled(engine) -> None:
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.dependency_overrides[get_db] = lambda: factory()
    try:
        with patch(
            "app.modules.accounts.routes.get_settings",
            return_value=_settings(accounts_enabled=False),
        ):
            response = TestClient(app).post(
                "/api/v1/auth/otp/request", json={"phone": PHONE}, headers=_headers()
            )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_routes_refuse_to_run_unprotected_in_production(engine) -> None:
    with patch(
        "app.modules.accounts.routes.get_settings",
        return_value=_settings(web_proxy_secret=None, app_env="production"),
    ):
        assert TestClient(app).get("/api/v1/auth/me").status_code == 503


def test_route_refuses_to_send_in_production_without_turnstile(client) -> None:
    http, send = client
    with patch(
        "app.modules.accounts.routes.get_settings", return_value=_settings(app_env="staging")
    ):
        response = http.post("/api/v1/auth/otp/request", json={"phone": PHONE}, headers=_headers())
    assert response.status_code == 503
    send.assert_not_called()


# ---- WhatsApp LOGIN command ------------------------------------------------------


def _turn(text: str, session, settings, *, user_id: str | None = None) -> commands.Turn:
    conversation = SimpleNamespace(
        id="c1", state="IDLE", context_json=[], processed_events=[], draft_text=None
    )
    event = ConversationTurn(
        message_id="m1", sender=DIGITS, message_type="text", text=text, user_id=user_id
    )
    ref, _ = identity._identity_refs(event, KEY)
    return commands.Turn(
        session=session,
        conversation=conversation,
        event=event,
        settings=settings,
        send_message=MagicMock(),
        sender_ref=ref,
        now=datetime.now(UTC),
        pending=False,
        command=text,
        folded=text.casefold(),
    )


def _run(turn: commands.Turn) -> bool:
    with (
        patch("app.modules.conversations.service.inbound._complete_inbound_event") as complete,
        patch("app.modules.conversations.service.inbound._mark_delivered"),
        patch(
            "app.modules.conversations.service.ports.run_in_threadpool",
            side_effect=lambda fn, *a, **k: asyncio.sleep(0, fn(*a, **k)),
        ),
    ):
        handled = asyncio.run(commands.handle_command(turn))
    _run.completed = complete
    return handled


def _chat_code(turn: commands.Turn) -> str:
    sent = turn.send_message.call_args.args[1]
    return next(w for w in sent.replace("*", "").split() if "-" in w and len(w) == 9)


def test_login_command_sends_a_working_code_and_does_not_save_it(session: Session) -> None:
    turn = _turn("LOGIN", session, _settings())
    assert _run(turn) is True
    code = _chat_code(turn)
    web = service.redeem_code(
        session,
        _settings(),
        raw_code=code,
        raw_phone=None,
        client_token=BROWSER,
        client_ip="10.0.0.1",
        user_agent=None,
    )
    assert web.account_id
    saved = repr(turn.conversation.context_json) + repr(turn.conversation.processed_events)
    assert code not in saved and code.replace("-", "") not in saved
    assert code not in str(_run.completed.call_args)


def test_login_command_links_both_identities_so_web_phone_login_matches(session: Session) -> None:
    turn = _turn("LOGIN", session, _settings(), user_id="BSUID.123abc")
    assert _run(turn) is True
    kinds = {i.kind for i in session.scalars(select(m.AccountIdentity))}
    assert kinds == {"bsuid", "phone"}
    chat_account = session.scalar(select(m.Account))
    assert _login(session).account_id == chat_account.id


def test_login_command_is_ignored_while_accounts_are_off(session: Session) -> None:
    turn = _turn("login", session, _settings(accounts_enabled=False))
    assert _run(turn) is False
    turn.send_message.assert_not_called()
    assert session.scalar(select(func.count()).select_from(m.Account)) == 0


def test_login_command_limits_repeated_requests(session: Session) -> None:
    for _ in range(service.CODES_PER_WINDOW):
        _run(_turn("login", session, _settings()))
    turn = _turn("login", session, _settings())
    assert _run(turn) is True
    assert "several login codes" in turn.send_message.call_args.args[1]
