"""Insights: k-anonymity, no identifiers in the response, key guard."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.case_graph import models as graph_models  # noqa: F401
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.insights import service
from app.modules.insights.routes import router
from app.modules.investigations import models

KEY = "insights-secret-key"
CLAIM = "The government has banned mobile money transfers above 5000 shillings"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
_n = iter(range(10**6))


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

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = db
    holder = SimpleNamespace(key=KEY)

    def settings():
        return SimpleNamespace(insights_api_key=holder.key)

    with patch("app.modules.insights.routes.get_settings", side_effect=settings):
        yield SimpleNamespace(http=TestClient(app), factory=factory, settings=holder)


def add_case(
    session,
    owner,
    claim=CLAIM,
    *,
    status="SUPPORTED",
    outcome=None,
    age_days=1,
    claim_type="CHECKABLE_EVENT",
):
    if session.get(models.User, owner) is None:
        session.add(models.User(id=owner, external_subject=f"s-{owner}"))
    inv = models.Investigation(
        id=uuid4(),
        reference=f"AZ-I{next(_n):05d}",
        owner_id=owner,
        channel=Channel.WEB,
        input_type=InputType.TEXT,
        status=InvestigationStatus.COMPLETE,
        created_at=datetime.now(UTC) - timedelta(days=age_days),
    )
    session.add(inv)
    session.flush()
    c = models.Claim(
        investigation_id=inv.id, text=claim, normalized_text=claim.lower(), claim_type=claim_type
    )
    session.add(c)
    session.flush()
    session.add(
        models.Finding(
            investigation_id=inv.id,
            claim_id=c.id,
            status=status,
            statement="s",
            confidence_detail={"outcome": {"code": outcome}} if outcome else None,
        )
    )
    session.commit()
    return inv


def seed(world, owners, cases_each=1, claim=CLAIM):
    ids = [uuid4() for _ in range(owners)]
    with world.factory() as s:
        for owner in ids:
            for _ in range(cases_each):
                add_case(s, owner, claim, outcome="CONFIRMED_BY_SEVERAL")
    return ids


def get(world, key=KEY, **params):
    headers = {"X-Insights-Key": key} if key is not None else {}
    return world.http.get("/api/v1/insights/summary", headers=headers, params=params)


@pytest.mark.parametrize("owners, listed", [(4, False), (5, True), (6, True)])
def test_claim_in_circulation_k_edges(world, owners, listed):
    seed(world, owners)
    body = get(world).json()
    claims = [c["claim"] for c in body["claims_in_circulation"]]
    assert (service.claim_key(CLAIM) in claims) is listed


def test_many_cases_from_few_accounts_is_not_circulation(world):
    seed(world, owners=4, cases_each=5)  # 20 cases, 4 accounts
    assert get(world).json()["claims_in_circulation"] == []


def test_unique_claim_never_appears(world):
    seed(world, 6)
    with world.factory() as s:
        add_case(s, uuid4(), "Unique secret claim about my neighbour Wanjiku Kamau")
    text = get(world).text
    assert "wanjiku" not in text.lower() and "neighbour" not in text.lower()


def test_no_identifiers_in_response(world):
    owners = seed(world, 6)
    with world.factory() as s:
        refs = [
            r
            for (r,) in s.execute(
                models.Investigation.__table__.select().with_only_columns(
                    models.Investigation.reference
                )
            )
        ]
        case_ids = [
            i
            for (i,) in s.execute(
                models.Investigation.__table__.select().with_only_columns(models.Investigation.id)
            )
        ]
    r = get(world)
    assert r.status_code == 200
    text = r.text
    for owner in owners:
        assert str(owner) not in text and owner.hex not in text
    for ref in refs:
        assert ref not in text
    for cid in case_ids:
        assert str(cid) not in text
    assert "owner" not in text.lower()
    assert r.headers["cache-control"] == "no-store"


def test_aggregates_shape_and_buckets(world):
    seed(world, 6)
    with world.factory() as s:
        for _ in range(2):  # a small verdict bucket: 2 cases, folded into other
            add_case(s, uuid4(), "Some other claim " + str(next(_n)), status="CONTRADICTED")
    body = get(world).json()
    assert body["total_cases"] == 8
    # Two CONTRADICTED cases are too few to show, and "other" would then reveal them by
    # subtraction, so the smallest shown bucket is folded in with them.
    assert body["cases_per_verdict"] == {"other": 8}
    assert body["outcome_codes"] == {"CONFIRMED_BY_SEVERAL": 6}
    assert sum(body["languages"].values()) == 8
    assert body["topics"]["claim_type:CHECKABLE_EVENT"] == 8
    assert sum(body["cases_per_day"].values()) == 8


def test_large_buckets_are_shown_separately(world):
    with world.factory() as s:
        for _ in range(5):
            add_case(s, uuid4(), "Claim a " + str(next(_n)), status="SUPPORTED")
        for _ in range(5):
            add_case(s, uuid4(), "Claim b " + str(next(_n)), status="CONTRADICTED")
    body = get(world).json()
    assert body["cases_per_verdict"] == {"CONTRADICTED": 5, "SUPPORTED": 5}


def test_other_is_never_small_and_total_not_recoverable():
    rows = [
        service.CaseRow(owner=i, day=datetime(2026, 12, 1).date(), verdicts=frozenset({"A"}))
        for i in range(6)
    ] + [service.CaseRow(owner=100, day=datetime(2026, 12, 1).date(), verdicts=frozenset({"B"}))]
    body = service.aggregate(rows, days=30)
    # One lone B case must not be derivable as total minus the shown buckets.
    shown = sum(body["cases_per_verdict"].values())
    assert body["total_cases"] == 7
    assert shown == 0 or shown == 7 or "other" in body["cases_per_verdict"]
    assert body["cases_per_verdict"].get("B") is None


def test_small_window_shows_nothing(world):
    seed(world, 4)
    body = get(world).json()
    assert body["total_cases"] is None
    assert body["claims_in_circulation"] == [] and body["cases_per_day"] == {}


def test_window_excludes_old_cases(world):
    ids = [uuid4() for _ in range(6)]
    with world.factory() as s:
        for owner in ids:
            add_case(s, owner, age_days=40)
    assert get(world, days=30).json()["total_cases"] is None
    assert get(world, days=60).json()["total_cases"] == 6


def test_phone_and_link_claims_are_withheld(world):
    seed(world, 6, claim="Send money to 0712345678 to claim your prize")
    seed(world, 6, claim="Click https://prize.example/win now")
    assert get(world).json()["claims_in_circulation"] == []


def test_election_topic_counts(world):
    seed(world, 6, claim="IEBC has declared the results of the presidential election")
    body = get(world).json()
    assert body["topics"].get("election:RESULTS") == 6


def test_language_guess():
    assert service.guess_language("Serikali imesema kuwa uchaguzi ni leo") == "sw"
    assert service.guess_language("The minister said that the road is closed") == "en"
    assert service.guess_language("The minister said serikali ni sawa na wananchi") == "mixed"
    assert service.guess_language("12345") == "other"


def test_wrong_missing_and_unset_key(world):
    seed(world, 6)
    assert get(world, key=None).status_code == 401
    assert get(world, key="wrong").status_code == 401
    assert get(world, key=KEY.upper()).status_code == 401
    assert get(world).status_code == 200
    world.settings.key = None
    assert get(world).status_code == 503
    assert get(world, key=None).status_code == 503
    world.settings.key = ""
    assert get(world).status_code == 503


def test_secretstr_setting_is_supported(world):
    world.settings.key = SecretStr(KEY)
    assert get(world).status_code == 200


def test_days_bounds(world):
    assert get(world, days=0).status_code == 422
    assert get(world, days=400).status_code == 422


def test_response_is_json_with_only_expected_keys(world):
    seed(world, 6)
    body = json.loads(get(world).text)
    assert set(body) == {
        "window_days",
        "k",
        "total_cases",
        "cases_per_day",
        "cases_per_verdict",
        "outcome_codes",
        "topics",
        "languages",
        "claims_in_circulation",
    }
