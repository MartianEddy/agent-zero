"""Cases follow the account: signed-in requests share one history across devices, and the
cases a browser made before signing in are adopted by the account, and only those."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.domain.investigation import Channel, InputType
from app.main import app
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.accounts import service
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models  # noqa: F401
from app.modules.investigations.service import DEV_USER_ID, InvestigationService

PROXY = "proxy-secret-for-tests"
BROWSER_A = "a" * 43
BROWSER_B = "b" * 43
BROWSER_C = "c" * 43


def _settings(**overrides) -> SimpleNamespace:
    values = {
        "whatsapp_identity_key": SecretStr("k" * 40),
        "login_code_ttl_seconds": 300,
        "web_session_ttl_days": 30,
        "login_otp_daily_cap": 300,
        "accounts_enabled": True,
        "web_proxy_secret": SecretStr(PROXY),
        "web_client_identity_key": SecretStr("identity-key"),
        "turnstile_secret_key": None,
        "whatsapp_login_template": None,
        "whatsapp_login_template_language": "en",
        "app_env": "development",
        "auth_mode": "disabled",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = db
    state = {"settings": _settings()}

    def current():
        return state["settings"]

    with (
        patch("app.modules.investigations.routes.get_settings", side_effect=current),
        patch("app.modules.accounts.routes.get_settings", side_effect=current),
    ):
        yield SimpleNamespace(http=TestClient(app), factory=factory, state=state)
    app.dependency_overrides.clear()


def _headers(browser: str, session: str | None = None) -> dict[str, str]:
    headers = {"x-agent-zero-proxy": PROXY, "x-agent-zero-client": browser}
    if session:
        headers["x-agent-zero-session"] = session
    return headers


def _sign_in(world, browser: str, phone: str = "0712345678") -> str:
    """Sign in through the real routes, as the web server would, from this browser."""
    with world.factory() as db:
        code = service.request_phone_code(
            db,
            world.state["settings"],
            phone=service.normalize_phone(phone),
            client_token=None,
            client_ip=None,
        ).code
        db.commit()
    response = world.http.post(
        "/api/v1/auth/otp/verify",
        json={"phone": phone, "code": code},
        headers=_headers(browser),
    )
    assert response.status_code == 200, response.text
    return response.json()["session_token"]


def _create(world, browser: str, session: str | None = None) -> dict:
    response = world.http.post(
        "/api/v1/investigations",
        json={"input_type": "TEXT", "content": "Nairobi is the capital of Kenya."},
        headers=_headers(browser, session),
    )
    assert response.status_code == 202, response.text
    return response.json()


def _ids(world, browser: str, session: str | None = None) -> list[str]:
    response = world.http.get("/api/v1/investigations", headers=_headers(browser, session))
    assert response.status_code == 200
    return [item["id"] for item in response.json()]


def test_a_signed_in_person_sees_the_same_cases_on_every_device(world) -> None:
    token = _sign_in(world, BROWSER_A)
    case = _create(world, BROWSER_A, token)

    assert _ids(world, BROWSER_B, token) == [case["id"]]
    other_device = world.http.get(
        f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_B, token)
    )
    assert other_device.status_code == 200
    # Without the session the other browser has its own, empty history.
    assert _ids(world, BROWSER_B) == []
    assert (
        world.http.get(f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_B))
    ).status_code == 404


def test_another_account_cannot_see_the_cases(world) -> None:
    mine = _sign_in(world, BROWSER_A, "0712345678")
    case = _create(world, BROWSER_A, mine)
    theirs = _sign_in(world, BROWSER_B, "0722000111")

    assert _ids(world, BROWSER_B, theirs) == []
    denied = world.http.get(
        f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_B, theirs)
    )
    assert denied.status_code == 404


def test_signing_in_adopts_this_browsers_earlier_cases_only(world) -> None:
    earlier = _create(world, BROWSER_A)
    someone_elses = _create(world, BROWSER_C)

    token = _sign_in(world, BROWSER_A)

    assert _ids(world, BROWSER_B, token) == [earlier["id"]]
    # Another browser's anonymous cases are untouched.
    assert _ids(world, BROWSER_C) == [someone_elses["id"]]
    assert someone_elses["id"] not in _ids(world, BROWSER_B, token)


def test_after_sign_in_the_browser_alone_no_longer_holds_the_case(world) -> None:
    _create(world, BROWSER_A)
    token = _sign_in(world, BROWSER_A)
    assert len(_ids(world, BROWSER_A, token)) == 1
    assert _ids(world, BROWSER_A) == []


def test_signing_out_returns_to_an_anonymous_history(world) -> None:
    token = _sign_in(world, BROWSER_A)
    _create(world, BROWSER_A, token)
    out = world.http.post("/api/v1/auth/logout", headers=_headers(BROWSER_A, token))
    assert out.status_code == 204
    assert _ids(world, BROWSER_A, token) == []


def test_a_bad_session_falls_back_to_the_browser_not_an_error(world) -> None:
    case = _create(world, BROWSER_A)
    assert _ids(world, BROWSER_A, "not-a-real-session") == [case["id"]]


def test_sessions_are_ignored_while_accounts_are_off(world) -> None:
    token = _sign_in(world, BROWSER_A)
    case = _create(world, BROWSER_A, token)
    world.state["settings"] = _settings(accounts_enabled=False)
    assert _ids(world, BROWSER_A, token) == []
    assert _ids(world, BROWSER_A) == []
    world.state["settings"] = _settings()
    assert _ids(world, BROWSER_B, token) == [case["id"]]


def test_deleting_the_account_ends_access_to_its_cases(world) -> None:
    token = _sign_in(world, BROWSER_A)
    case = _create(world, BROWSER_A, token)
    world.http.delete("/api/v1/auth/account", headers=_headers(BROWSER_A, token))
    assert _ids(world, BROWSER_A, token) == []
    assert (
        world.http.get(f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_A, token))
    ).status_code == 404


# ---- cases made on WhatsApp --------------------------------------------------------

PHONE = "0712345678"
DIGITS = "254712345678"


def _whatsapp_case(world, digits: str = DIGITS, ref: str | None = None) -> dict:
    """A case the way the WhatsApp flow stores it: the shared WhatsApp owner plus a sender ref."""
    sender_ref = ref or service.sender_reference(world.state["settings"], digits)
    with world.factory() as db:
        case = InvestigationService(db).create(
            owner_id=DEV_USER_ID,
            content="The budget doubled.",
            input_type=InputType.TEXT,
            idempotency_key=f"wa-{sender_ref[:8]}",
            channel=Channel.WHATSAPP,
            source_metadata={"sender_ref": sender_ref, "platform": "meta_cloud_api"},
        )
        return {"id": str(case.id), "reference": case.reference}


def test_a_signed_in_person_sees_the_cases_they_made_on_whatsapp(world) -> None:
    case = _whatsapp_case(world)
    token = _sign_in(world, BROWSER_A, PHONE)

    assert case["id"] in _ids(world, BROWSER_B, token)
    path = f"/api/v1/investigations/{case['id']}"
    opened = world.http.get(path, headers=_headers(BROWSER_B, token))
    assert opened.status_code == 200
    by_reference = world.http.get(
        f"/api/v1/investigations/reference/{case['reference']}", headers=_headers(BROWSER_B, token)
    )
    assert by_reference.status_code == 200
    history = world.http.get("/api/v1/investigations/history", headers=_headers(BROWSER_B, token))
    assert case["id"] in [item["id"] for item in history.json()]
    results = world.http.get(
        f"/api/v1/investigations/{case['id']}/results", headers=_headers(BROWSER_B, token)
    )
    assert results.status_code == 200


def test_whatsapp_cases_stay_hidden_from_everyone_else(world) -> None:
    case = _whatsapp_case(world)
    # Not signed in.
    assert case["id"] not in _ids(world, BROWSER_A)
    assert world.http.get(
        f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_A)
    ).status_code == 404
    # Signed in with a different number.
    other = _sign_in(world, BROWSER_B, "0722000111")
    assert case["id"] not in _ids(world, BROWSER_B, other)
    assert world.http.get(
        f"/api/v1/investigations/{case['id']}", headers=_headers(BROWSER_B, other)
    ).status_code == 404


def test_a_whatsapp_case_with_another_senders_reference_is_not_shown(world) -> None:
    _whatsapp_case(world, digits="254799000999")
    token = _sign_in(world, BROWSER_A, PHONE)
    assert _ids(world, BROWSER_A, token) == []


def test_chat_identity_linked_after_sign_up_exposes_that_chat_history(world) -> None:
    """A person signs up on the web, later messages from WhatsApp (keyed by a BSUID)."""
    token = _sign_in(world, BROWSER_A, PHONE)
    chat_ref = service.sender_reference(world.state["settings"], "BSUID.abc123")
    case = _whatsapp_case(world, ref=chat_ref)
    assert case["id"] not in _ids(world, BROWSER_A, token)  # not linked yet
    with world.factory() as db:
        phone_ref = service.sender_reference(world.state["settings"], DIGITS)
        service.link_known_identities(db, [(chat_ref, "bsuid"), (phone_ref, "phone")])
        db.commit()
    assert case["id"] in _ids(world, BROWSER_A, token)


def test_whatsapp_cases_are_read_only_from_the_web(world) -> None:
    case = _whatsapp_case(world)
    token = _sign_in(world, BROWSER_A, PHONE)
    retry = world.http.post(
        f"/api/v1/investigations/{case['id']}/retry", headers=_headers(BROWSER_A, token)
    )
    assert retry.status_code == 404


def test_deleting_the_account_hides_the_whatsapp_cases_again(world) -> None:
    case = _whatsapp_case(world)
    token = _sign_in(world, BROWSER_A, PHONE)
    assert case["id"] in _ids(world, BROWSER_A, token)
    world.http.delete("/api/v1/auth/account", headers=_headers(BROWSER_A, token))
    assert case["id"] not in _ids(world, BROWSER_A, token)
    assert case["id"] not in _ids(world, BROWSER_A)


# ---- daily limits ------------------------------------------------------------------


def _limits(world, **values) -> None:
    world.state["settings"] = _settings(**values)


_submission_counter = iter(range(10**9))


def _try_create(world, browser: str, session: str | None = None):
    # Each call is a different claim: the same text twice inside two minutes is deliberately
    # treated as one case (double-click protection), which would hide the daily limit.
    return world.http.post(
        "/api/v1/investigations",
        json={
            "input_type": "TEXT",
            "content": f"Nairobi is the capital of Kenya, check number {next(_submission_counter)}.",
        },
        headers=_headers(browser, session),
    )


def test_an_anonymous_browser_is_stopped_at_its_daily_limit(world) -> None:
    _limits(world, daily_case_limit_anonymous=2)
    assert _try_create(world, BROWSER_A).status_code == 202
    assert _try_create(world, BROWSER_A).status_code == 202
    blocked = _try_create(world, BROWSER_A)
    assert blocked.status_code == 429
    detail = blocked.json()["detail"]
    assert "limit of 2 checks" in detail and "Try again in about" in detail
    assert "Sign in with your WhatsApp number" in detail
    assert int(blocked.headers["retry-after"]) > 0
    # Another browser has its own allowance.
    assert _try_create(world, BROWSER_B).status_code == 202


def test_signing_in_raises_the_limit(world) -> None:
    _limits(world, daily_case_limit_anonymous=1, daily_case_limit_account=3)
    token = _sign_in(world, BROWSER_A)
    for _ in range(3):
        assert _try_create(world, BROWSER_A, token).status_code == 202
    blocked = _try_create(world, BROWSER_A, token)
    assert blocked.status_code == 429
    assert "Sign in with your WhatsApp number" not in blocked.json()["detail"]


def test_adopted_cases_count_toward_the_account_limit(world) -> None:
    _limits(world, daily_case_limit_anonymous=5, daily_case_limit_account=2)
    _try_create(world, BROWSER_A)
    _try_create(world, BROWSER_A)
    token = _sign_in(world, BROWSER_A)  # adopts both
    assert _try_create(world, BROWSER_A, token).status_code == 429


def test_the_global_limit_stops_everyone(world) -> None:
    _limits(world, daily_case_limit_anonymous=10, daily_case_limit_global=2)
    assert _try_create(world, BROWSER_A).status_code == 202
    assert _try_create(world, BROWSER_B).status_code == 202
    blocked = _try_create(world, BROWSER_C)
    assert blocked.status_code == 429
    assert "daily limit of 2 checks" in blocked.json()["detail"]
    assert "Sign in" not in blocked.json()["detail"]


def test_zero_turns_a_limit_off(world) -> None:
    _limits(world, daily_case_limit_anonymous=0, daily_case_limit_global=0)
    for _ in range(4):
        assert _try_create(world, BROWSER_A).status_code == 202


def test_old_cases_do_not_count(world) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.modules.investigations.models import Investigation

    _limits(world, daily_case_limit_anonymous=1)
    assert _try_create(world, BROWSER_A).status_code == 202
    assert _try_create(world, BROWSER_A).status_code == 429
    with world.factory() as db:
        db.execute(update(Investigation).values(created_at=datetime.now(UTC) - timedelta(hours=25)))
        db.commit()
    assert _try_create(world, BROWSER_A).status_code == 202


def test_claim_review_is_refused_at_the_limit_before_any_model_call(world) -> None:
    _limits(world, daily_case_limit_anonymous=1)
    assert _try_create(world, BROWSER_A).status_code == 202
    with patch("app.modules.investigations.routes.ModelGateway") as gateway:
        blocked = world.http.post(
            "/api/v1/investigations/triage",
            json={"input_type": "TEXT", "content": "The budget doubled."},
            headers=_headers(BROWSER_A),
        )
    assert blocked.status_code == 429
    gateway.assert_not_called()
