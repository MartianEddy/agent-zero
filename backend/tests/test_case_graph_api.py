"""Case graph API, owner scoping, review memory, refresh hook and a 5k-case sanity run."""

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.main import app
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.case_graph import service
from app.modules.case_graph.models import CaseEdge
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models
from app.modules.investigations.routes import web_owner_for

PROXY = "proxy-secret-for-tests"
IDENTITY = "identity-key"
ALICE = "a" * 43
BOB = "b" * 43

RATE = "Central Bank of Kenya has banned mobile loans from Safaricom this week"
RATE_URL = "https://www.cbk.go.ke/notice/12"


def _settings():
    return SimpleNamespace(
        web_proxy_secret=SecretStr(PROXY),
        web_client_identity_key=SecretStr(IDENTITY),
        accounts_enabled=False,
        app_env="development",
        auth_mode="disabled",
    )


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
    with patch("app.modules.investigations.routes.get_settings", side_effect=_settings):
        yield SimpleNamespace(http=TestClient(app), factory=factory)
    app.dependency_overrides.clear()


def headers(browser):
    return {"x-agent-zero-proxy": PROXY, "x-agent-zero-client": browser}


def owner_of(browser):
    return web_owner_for(browser, IDENTITY)


_counter = iter(range(10**9))


def add_case(
    session,
    owner,
    claim,
    urls=(),
    *,
    status=InvestigationStatus.COMPLETE,
    verdict="SUPPORTED",
    age_minutes=0,
):
    n = next(_counter)
    if session.get(models.User, owner) is None:
        session.add(models.User(id=owner, external_subject=f"s-{owner}"))
    inv = models.Investigation(
        id=uuid4(),
        reference=f"AZ-{n:08d}",
        owner_id=owner,
        channel=Channel.WEB,
        input_type=InputType.TEXT,
        status=status,
        created_at=datetime.now(UTC) - timedelta(minutes=age_minutes),
    )
    session.add(inv)
    session.flush()
    claim_row = models.Claim(investigation_id=inv.id, text=claim, normalized_text=claim.lower())
    session.add(claim_row)
    for url in urls:
        session.add(models.Source(investigation_id=inv.id, url=url))
    if verdict:
        session.flush()
        session.add(
            models.Finding(
                investigation_id=inv.id, claim_id=claim_row.id, status=verdict, statement="s"
            )
        )
    session.commit()
    return inv


def seed_pair(world, browser):
    with world.factory() as s:
        a = add_case(s, owner_of(browser), RATE, [RATE_URL], age_minutes=5)
        b = add_case(
            s,
            owner_of(browser),
            "Is it true " + RATE,
            ["https://cbk.go.ke/notice/12?utm_source=wa"],
            verdict="CONTRADICTED",
        )
        c = add_case(
            s, owner_of(browser), "Marathon in Kisumu in March", ["https://example.org/run"]
        )
    return a, b, c


def test_rebuild_and_graph_shape(world):
    a, b, c = seed_pair(world, ALICE)
    r = world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1
    body = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    assert {n["id"] for n in body["nodes"]} == {str(a.id), str(b.id), str(c.id)}
    node = next(n for n in body["nodes"] if n["id"] == str(a.id))
    assert set(node) == {
        "id",
        "reference",
        "title",
        "status",
        "verdict",
        "confidence_score",
        "cluster_id",
        "created_at",
    }
    assert node["verdict"] == "SUPPORTED" and node["status"] == "COMPLETE"
    (edge,) = body["edges"]
    assert set(edge) == {"id", "source", "target", "score", "strength", "status", "reasons"}
    assert edge["strength"] == "STRONG" and edge["status"] == "SUGGESTED"
    assert {edge["source"], edge["target"]} == {str(a.id), str(b.id)}
    assert all(set(r) == {"kind", "value", "text"} for r in edge["reasons"])
    (cluster,) = body["clusters"]
    assert cluster["size"] == 2 and set(cluster["case_ids"]) == {str(a.id), str(b.id)}
    assert cluster["verdict_mix"] == {"SUPPORTED": 1, "CONTRADICTED": 1}
    assert cluster["label"] == "cbk.go.ke/notice/12"[: len("cbk.go.ke")] or cluster["label"]
    assert node["cluster_id"] == cluster["id"]
    isolated = next(n for n in body["nodes"] if n["id"] == str(c.id))
    assert isolated["cluster_id"] is None


def test_rebuild_is_idempotent(world):
    seed_pair(world, ALICE)
    first = world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE)).json()
    second = world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE)).json()
    assert first["created"] == 1
    assert (second["created"], second["updated"], second["removed"]) == (0, 0, 0)
    with world.factory() as s:
        assert s.scalar(select(func.count(CaseEdge.id))) == 1


def test_related_endpoint(world):
    a, b, c = seed_pair(world, ALICE)
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    r = world.http.get(f"/api/v1/investigations/{a.id}/related", headers=headers(ALICE))
    assert r.status_code == 200
    (item,) = r.json()["items"]
    assert item["id"] == str(b.id) and item["reference"] == b.reference
    assert item["score"] >= 0.7 and item["reasons"]
    assert world.http.get(
        f"/api/v1/investigations/{c.id}/related", headers=headers(ALICE)
    ).json() == {"items": []}


def test_review_confirm_and_reject_is_remembered(world):
    a, b, _ = seed_pair(world, ALICE)
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    edge_id = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()["edges"][0]["id"]

    bad = world.http.post(
        f"/api/v1/graph/edges/{edge_id}/review", json={"decision": "MAYBE"}, headers=headers(ALICE)
    )
    assert bad.status_code == 422
    ok = world.http.post(
        f"/api/v1/graph/edges/{edge_id}/review",
        json={"decision": "CONFIRMED"},
        headers=headers(ALICE),
    )
    assert ok.json()["status"] == "CONFIRMED"
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    assert (
        world.http.get("/api/v1/graph", headers=headers(ALICE)).json()["edges"][0]["status"]
        == "CONFIRMED"
    )

    world.http.post(
        f"/api/v1/graph/edges/{edge_id}/review",
        json={"decision": "REJECTED"},
        headers=headers(ALICE),
    )
    again = world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE)).json()
    assert again["created"] == 0
    graph = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    assert graph["edges"] == [] and graph["clusters"] == []
    shown = world.http.get("/api/v1/graph?include_rejected=true", headers=headers(ALICE)).json()
    assert [e["status"] for e in shown["edges"]] == ["REJECTED"]
    assert world.http.get(
        f"/api/v1/investigations/{a.id}/related", headers=headers(ALICE)
    ).json() == {"items": []}
    # a refresh of either case must not bring the pair back
    with world.factory() as s:
        service.refresh_case_edges(s, owner_of(ALICE), a.id)
        assert s.scalar(select(CaseEdge.status)) == "REJECTED"
        assert s.scalar(select(func.count(CaseEdge.id))) == 1


def test_only_finished_cases_are_in_the_graph(world):
    with world.factory() as s:
        add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        add_case(s, owner_of(ALICE), RATE, [RATE_URL], status=InvestigationStatus.PROCESSING)
        add_case(s, owner_of(ALICE), RATE, [RATE_URL], status=InvestigationStatus.FAILED)
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    body = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    assert len(body["nodes"]) == 1 and body["edges"] == []


# ------------------------------------------------------------------ privacy


def test_users_never_see_or_link_each_others_cases(world):
    """Alice and Bob check the very same claim and cite the very same page."""
    with world.factory() as s:
        a1 = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        a2 = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        b1 = add_case(s, owner_of(BOB), RATE, [RATE_URL])
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    world.http.post("/api/v1/graph/rebuild", headers=headers(BOB))

    alice = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    assert {n["id"] for n in alice["nodes"]} == {str(a1.id), str(a2.id)}
    assert len(alice["edges"]) == 1
    assert str(b1.id) not in str(alice)
    assert b1.reference not in str(alice)

    bob = world.http.get("/api/v1/graph", headers=headers(BOB)).json()
    assert {n["id"] for n in bob["nodes"]} == {str(b1.id)}
    assert bob["edges"] == [] and bob["clusters"] == []
    assert str(a1.id) not in str(bob)

    with world.factory() as s:
        for edge in s.scalars(select(CaseEdge)):
            owners = {
                s.get(models.Investigation, edge.case_a_id).owner_id,
                s.get(models.Investigation, edge.case_b_id).owner_id,
            }
            assert owners == {edge.owner_id}


def test_other_users_ids_are_not_found(world):
    a1, a2, _ = seed_pair(world, ALICE)
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    edge_id = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()["edges"][0]["id"]

    assert (
        world.http.get(f"/api/v1/investigations/{a1.id}/related", headers=headers(BOB)).status_code
        == 404
    )
    unknown = world.http.get(f"/api/v1/investigations/{uuid4()}/related", headers=headers(BOB))
    assert (
        unknown.status_code == 404
        and unknown.json()
        == world.http.get(f"/api/v1/investigations/{a1.id}/related", headers=headers(BOB)).json()
    )
    hostile = world.http.post(
        f"/api/v1/graph/edges/{edge_id}/review", json={"decision": "REJECTED"}, headers=headers(BOB)
    )
    assert hostile.status_code == 404
    with world.factory() as s:
        assert s.scalar(select(CaseEdge.status)) == "SUGGESTED"
    # Bob's rebuild must not touch Alice's edges either
    world.http.post("/api/v1/graph/rebuild", headers=headers(BOB))
    with world.factory() as s:
        assert s.scalar(select(func.count(CaseEdge.id))) == 1


def test_refresh_never_crosses_owners(world):
    with world.factory() as s:
        add_case(s, owner_of(BOB), RATE, [RATE_URL])
        mine = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        result = service.refresh_case_edges(s, owner_of(ALICE), mine.id)
        assert result.created == 0
        assert s.scalar(select(func.count(CaseEdge.id))) == 0
        # asking to refresh someone else's case under my owner id is a no-op
        theirs = s.scalar(
            select(models.Investigation).where(models.Investigation.owner_id == owner_of(BOB))
        )
        assert service.refresh_case_edges(s, owner_of(ALICE), theirs.id).created == 0


def test_whatsapp_shared_owner_cases_are_not_linked_for_a_web_user(world):
    """WhatsApp senders share one owner id; the graph reads only the caller's own owner."""
    shared = uuid4()
    with world.factory() as s:
        add_case(s, shared, RATE, [RATE_URL])
        add_case(s, shared, RATE, [RATE_URL])
        add_case(s, owner_of(ALICE), "Marathon in Kisumu in March")
    world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
    body = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    assert len(body["nodes"]) == 1 and body["edges"] == []


def test_requires_the_web_proxy_secret(world):
    assert world.http.get("/api/v1/graph").status_code == 401
    assert world.http.post("/api/v1/graph/rebuild").status_code == 401


# ------------------------------------------------------------------ incremental hook


def test_refresh_case_edges_adds_only_that_cases_edges(world):
    with world.factory() as s:
        a = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        b = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        service.rebuild(s, owner_of(ALICE))
        c = add_case(s, owner_of(ALICE), RATE + " again", [RATE_URL])
        result = service.refresh_case_edges(s, owner_of(ALICE), c.id)
        assert result.created == 2 and result.removed == 0
        pairs = {(e.case_a_id, e.case_b_id) for e in s.scalars(select(CaseEdge))}
        assert len(pairs) == 3
        assert all(a.id in p or b.id in p for p in pairs)
        again = service.refresh_case_edges(s, owner_of(ALICE), c.id)
        assert (again.created, again.updated, again.removed) == (0, 0, 0)


def test_refresh_hook_is_off_by_default_and_never_raises(world, monkeypatch):
    with world.factory() as s:
        a = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        monkeypatch.delenv("CASE_GRAPH_AUTO_REFRESH", raising=False)
        assert service.refresh_after_completion(s, a) is None
        assert s.scalar(select(func.count(CaseEdge.id))) == 0
        monkeypatch.setenv("CASE_GRAPH_AUTO_REFRESH", "true")
        assert service.refresh_after_completion(s, a).created == 1
        with patch.object(service, "refresh_case_edges", side_effect=RuntimeError("boom")):
            assert service.refresh_after_completion(s, a) is None


# ------------------------------------------------------------------ performance


def test_5k_cases_rebuild_is_fast_enough(world):
    """5,000 synthetic cases in 250 topics of 20; checks time and that edges stay inside topics."""
    owner = owner_of(ALICE)
    topics = [
        (
            f"Ministry{t} announces policy{t} reform covering sector{t} and region{t} programme",
            f"https://gov{t}.example.go.ke/notice",
        )
        for t in range(250)
    ]
    with world.factory() as s:
        s.add(models.User(id=owner, external_subject="perf"))
        s.flush()
        now = datetime.now(UTC)
        invs, claims, sources = [], [], []
        for i in range(5000):
            text, url = topics[i % 250]
            inv = models.Investigation(
                id=uuid4(),
                reference=f"AZ-P{i:07d}",
                owner_id=owner,
                channel=Channel.WEB,
                input_type=InputType.TEXT,
                status=InvestigationStatus.COMPLETE,
                created_at=now - timedelta(seconds=i),
            )
            invs.append(inv)
            # unique words per case; the shared page keeps a topic together
            claims.append(
                models.Claim(
                    investigation_id=inv.id,
                    text=f"{text} ref{i} detail{i} note{i}",
                    normalized_text=text.lower(),
                )
            )
            sources.append(models.Source(investigation_id=inv.id, url=f"{url}/{i % 4}"))
        s.add_all(invs)
        s.flush()
        s.add_all(claims + sources)
        s.commit()
    with world.factory() as s:
        t0 = time.perf_counter()
        result = service.rebuild(s, owner)
        elapsed = time.perf_counter() - t0
        assert result.cases == 5000
        assert 0 < result.created <= 5000 * 25
        # each topic has 20 cases; per-case pruning bounds edges at about n*25
        assert elapsed < 60, f"rebuild took {elapsed:.1f}s"
        topic_of = {
            i.id: int(i.reference.removeprefix("AZ-P")) % 250
            for i in s.scalars(select(models.Investigation))
        }
        for e in s.scalars(select(CaseEdge)):
            assert topic_of[e.case_a_id] == topic_of[e.case_b_id]


def test_related_has_title_and_port_is_owner_scoped(world):
    from app.modules.case_graph.port import CaseGraphRelatedCases
    from app.modules.conversations import related as chat

    a, b, _ = seed_pair(world, ALICE)
    with world.factory() as s:
        service.rebuild(s, owner_of(ALICE))
    item = world.http.get(f"/api/v1/investigations/{a.id}/related", headers=headers(ALICE)).json()[
        "items"
    ][0]
    assert item["title"] == ("Is it true " + RATE)[:140]
    node = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()["nodes"][0]
    assert node["title"]

    port = CaseGraphRelatedCases(world.factory)
    assert isinstance(port, chat.RelatedCasesPort)
    mine = port.related_cases(owner_id=owner_of(ALICE), investigation_id=a.id)
    assert [r.reference for r in mine] == [b.reference] and mine[0].verdict == "CONTRADICTED"
    assert port.related_cases(owner_id=owner_of(BOB), investigation_id=a.id) == []
    assert chat.get_related_cases_provider() is not None  # registered by app.main


def _whatsapp_case(session, shared_owner, sender_ref, claim, url):
    inv = add_case(session, shared_owner, claim, [url])
    inv.channel = Channel.WHATSAPP
    session.add(
        models.Submission(
            investigation_id=inv.id,
            channel=Channel.WHATSAPP,
            input_type=InputType.TEXT,
            original_text=claim,
            source_metadata={"sender_ref": sender_ref},
        )
    )
    session.commit()
    return inv


def test_linked_whatsapp_cases_join_the_graph_but_strangers_do_not(world):
    """Same account on web and WhatsApp: its WhatsApp cases link with its web cases."""
    from sqlalchemy import and_

    shared = uuid4()
    with world.factory() as s:
        web_case = add_case(s, owner_of(ALICE), RATE, [RATE_URL])
        mine = _whatsapp_case(s, shared, "ref-alice", "Is it true " + RATE, RATE_URL)
        theirs = _whatsapp_case(s, shared, "ref-stranger", RATE, RATE_URL)

    def linked_clause():
        return and_(
            models.Investigation.owner_id == shared,
            models.Investigation.channel == Channel.WHATSAPP,
            models.Investigation.id.in_(
                select(models.Submission.investigation_id).where(
                    models.Submission.source_metadata["sender_ref"].as_string() == "ref-alice"
                )
            ),
        )

    with patch.object(service, "readable_by_web_user", linked_clause):
        world.http.post("/api/v1/graph/rebuild", headers=headers(ALICE))
        body = world.http.get("/api/v1/graph", headers=headers(ALICE)).json()
    ids = {n["id"] for n in body["nodes"]}
    assert ids == {str(web_case.id), str(mine.id)}
    assert str(theirs.id) not in ids
    assert len(body["edges"]) == 1


def test_refresh_hook_skips_whatsapp_cases(world, monkeypatch):
    monkeypatch.setenv("CASE_GRAPH_AUTO_REFRESH", "true")
    with world.factory() as s:
        inv = _whatsapp_case(s, uuid4(), "ref-x", RATE, RATE_URL)
        assert service.refresh_after_completion(s, inv) is None
