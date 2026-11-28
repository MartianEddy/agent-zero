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
from app.main import app
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.accounts import service
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models  # noqa: F401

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
