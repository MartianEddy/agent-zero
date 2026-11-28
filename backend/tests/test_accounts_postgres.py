"""Concurrency checks that need real PostgreSQL locking.

Skipped unless TEST_DATABASE_URL points at a migrated, disposable database, for example:
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5433/az_accounts_test
"""

import os
import threading
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.modules.accounts import models as m
from app.modules.accounts import service
from app.modules.conversations import models as conversation_models  # noqa: F401

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")

SETTINGS = SimpleNamespace(
    whatsapp_identity_key=SecretStr("k" * 40),
    login_code_ttl_seconds=300,
    web_session_ttl_days=30,
    login_otp_daily_cap=10_000,
)


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(URL, pool_size=40)
    yield engine
    engine.dispose()


def _parallel(fn, count: int) -> None:
    threads = [threading.Thread(target=fn, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _number(seed: str) -> str:
    return "07" + seed.zfill(8)[-8:]


def test_a_code_redeemed_in_parallel_has_one_winner(engine) -> None:
    raw = _number(str(int.from_bytes(os.urandom(3), "big")))
    phone = service.normalize_phone(raw)
    with Session(engine) as s:
        code = service.request_phone_code(
            s, SETTINGS, phone=phone, client_token=None, client_ip=None
        ).code
        s.commit()
    wins: list[int] = []

    def redeem(i: int) -> None:
        with Session(engine) as s:
            try:
                service.redeem_code(
                    s, SETTINGS, raw_code=code, raw_phone=raw,
                    client_token=None, client_ip=None, user_agent=None,
                )
                wins.append(i)
            except service.LoginRefused:
                pass

    _parallel(redeem, 12)
    assert len(wins) == 1


def test_first_contact_in_parallel_creates_one_account(engine) -> None:
    ref = service.sender_reference(SETTINGS, "2547" + os.urandom(4).hex())
    ids: list = []

    def make(_: int) -> None:
        with Session(engine) as s:
            ids.append(service.get_or_create_account(s, refs=[(ref, "phone")]).id)
            s.commit()

    _parallel(make, 12)
    assert len(set(ids)) == 1
    with Session(engine) as s:
        count = s.scalar(
            select(func.count())
            .select_from(m.AccountIdentity)
            .where(m.AccountIdentity.identity_ref == ref)
        )
    assert count == 1


def test_parallel_code_requests_respect_the_per_number_limit(engine) -> None:
    phone = service.normalize_phone(_number(str(int.from_bytes(os.urandom(3), "big"))))
    accepted: list[int] = []

    def ask(i: int) -> None:
        with Session(engine) as s:
            try:
                service.request_phone_code(
                    s, SETTINGS, phone=phone, client_token=None, client_ip=None
                )
                s.commit()
                accepted.append(i)
            except service.LoginRefused:
                pass

    _parallel(ask, 12)
    assert len(accepted) == service.CODES_PER_WINDOW


def test_parallel_wrong_guesses_cannot_exceed_the_tries_per_code(engine) -> None:
    raw = _number(str(int.from_bytes(os.urandom(3), "big")))
    phone = service.normalize_phone(raw)
    with Session(engine) as s:
        code = service.request_phone_code(
            s, SETTINGS, phone=phone, client_token=None, client_ip=None
        ).code
        s.commit()
    wrong = "000000" if code != "000000" else "111111"

    def guess(_: int) -> None:
        with Session(engine) as s:
            try:
                service.redeem_code(
                    s, SETTINGS, raw_code=wrong, raw_phone=raw,
                    client_token=None, client_ip=None, user_agent=None,
                )
            except service.LoginRefused:
                pass

    _parallel(guess, 40)
    ref = service.sender_reference(SETTINGS, phone.digits)
    with Session(engine) as s:
        record = s.scalar(select(m.LoginCode).where(m.LoginCode.identity_ref == ref))
    assert record.failed_attempts == service.MAX_FAILED_TRIES_PER_CODE
    assert record.used_at is not None
