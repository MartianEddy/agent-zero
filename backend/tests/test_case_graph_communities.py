"""Communities, claim bursts, centrality and per-account isolation of the case graph."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from itertools import combinations
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.case_graph import algorithms as alg
from app.modules.case_graph import service
from app.modules.case_graph.models import CaseEdge
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CLAIM = "Central Bank of Kenya has banned mobile loans from Safaricom this week"


def edge(a, b, score=0.8, feats=("cbk.go.ke",)):
    return alg.Edge(a, b, score, "STRONG", (alg.Reason("shared_domain", score, "t", feats),))


def clique(prefix, n, score=0.8, feats=("cbk.go.ke",)):
    ids = [f"{prefix}{i}" for i in range(n)]
    return ids, [edge(a, b, score, feats) for a, b in combinations(ids, 2)]


# ------------------------------------------------------------ communities


def test_one_weak_bridge_does_not_merge_two_stories():
    a, ea = clique("a", 5, feats=("cbk.go.ke",))
    b, eb = clique("b", 5, feats=("kplc.co.ke",))
    bridge = [edge("a0", "b0", 0.36, ())]
    groups = alg.clusters(a + b, ea + eb + bridge)
    members = [set(g.case_ids) for g in groups]
    assert set(a) in members and set(b) in members
    assert not any(set(a) & m and set(b) & m for m in members)
    assert {g.label for g in groups} == {"cbk.go.ke", "kplc.co.ke"}


def test_chained_pairs_do_not_become_one_cluster():
    """Pairs joined end to end by weak links: connected components would give one cluster."""
    ids, edges = [], []
    for k in range(12):
        x, y = f"p{k}x", f"p{k}y"
        ids += [x, y]
        edges.append(edge(x, y, 0.9, (f"story{k}.ke",)))
        if k:
            edges.append(edge(f"p{k - 1}y", x, 0.36, ()))
    groups = alg.clusters(ids, edges)
    assert len(groups) > 1
    assert max(len(g.case_ids) for g in groups) <= 6
    # Each strong pair stays together.
    where = {c: g.id for g in groups for c in g.case_ids}
    assert all(where[f"p{k}x"] == where[f"p{k}y"] for k in range(12))


def test_clusters_are_deterministic_and_ids_stable_across_input_order():
    a, ea = clique("a", 4)
    b, eb = clique("b", 4, feats=("kplc.co.ke",))
    edges = ea + eb + [edge("a1", "b1", 0.4, ())]
    first = alg.clusters(a + b + ["z"], edges)
    for seed in range(5):
        rng = random.Random(seed)
        ids, shuffled = a + b + ["z"], list(edges)
        rng.shuffle(ids)
        rng.shuffle(shuffled)
        again = alg.clusters(ids, shuffled)
        assert [(g.id, g.case_ids, g.label, g.cohesion) for g in again] == [
            (g.id, g.case_ids, g.label, g.cohesion) for g in first
        ]


def test_cohesion_is_mean_pair_score():
    ids, edges = clique("a", 4, score=0.8)
    (g,) = alg.clusters(ids, edges)
    assert g.cohesion == 0.8
    loose = [edge("x", "y", 0.5), edge("y", "z", 0.5)]  # path: 2 of 3 pairs linked
    (g2,) = alg.clusters(["x", "y", "z"], loose)
    assert 0.3 < g2.cohesion < 0.4


# ------------------------------------------------------------ bursts


def test_burst_found_for_same_claim_in_short_window():
    cases = [(f"c{i}", NOW + timedelta(minutes=20 * i), [CLAIM]) for i in range(4)]
    (burst,) = alg.detect_bursts(cases)
    assert len(burst.case_ids) == 4
    assert "4 cases within 60 minutes" in burst.reason
    assert burst.claim == CLAIM


def test_burst_ignores_spread_out_few_and_different_claims():
    spread = [(f"s{i}", NOW + timedelta(days=3 * i), [CLAIM]) for i in range(4)]
    two = [
        ("t0", NOW + timedelta(days=60), [CLAIM]),
        ("t1", NOW + timedelta(days=60, minutes=5), [CLAIM]),
    ]
    other = [
        (f"o{i}", NOW + timedelta(minutes=i), [f"Topic {i} is entirely different news"])
        for i in range(4)
    ]
    assert alg.detect_bursts(spread + two + other) == []


def test_burst_matches_question_filler_and_case():
    texts = [CLAIM, "Is it true that " + CLAIM.upper(), "Fact check: " + CLAIM]
    cases = [(f"c{i}", NOW + timedelta(minutes=i), [t]) for i, t in enumerate(texts)]
    (burst,) = alg.detect_bursts(cases)
    assert len(burst.case_ids) == 3


# ------------------------------------------------------------ centrality


def test_centrality_hub_highest_isolated_zero():
    edges = [edge("hub", x, 0.7) for x in "abcd"] + [edge("a", "b", 0.5)]
    scores = alg.centrality(["hub", "a", "b", "c", "d", "lonely"], edges)
    assert scores["hub"] == 1.0
    assert scores["lonely"] == 0.0
    assert scores["a"] > scores["c"] > 0
    assert alg.centrality(["a", "b"], []) == {"a": 0.0, "b": 0.0}


# ------------------------------------------------------------ database level


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


_n = iter(range(10**9))


def add(session, owner, claim, *, minutes=0, urls=()):
    n = next(_n)
    if session.get(models.User, owner) is None:
        session.add(models.User(id=owner, external_subject=f"s-{owner}"))
    inv = models.Investigation(
        id=uuid4(),
        reference=f"AZ-{n:08d}",
        owner_id=owner,
        channel=Channel.WEB,
        input_type=InputType.TEXT,
        status=InvestigationStatus.COMPLETE,
        created_at=NOW + timedelta(minutes=minutes),
    )
    session.add(inv)
    session.flush()
    c = models.Claim(investigation_id=inv.id, text=claim, normalized_text=claim.lower())
    session.add(c)
    for u in urls:
        session.add(models.Source(investigation_id=inv.id, url=u))
    session.flush()
    session.add(
        models.Finding(investigation_id=inv.id, claim_id=c.id, status="SUPPORTED", statement="s")
    )
    session.commit()
    return inv


def story(session, owner):
    """Three cases of one claim 10 minutes apart, plus an unrelated case."""
    cases = [
        add(session, owner, CLAIM, minutes=10 * i, urls=["https://cbk.go.ke/notice/12"])
        for i in range(3)
    ]
    other = add(
        session, owner, "Marathon in Kisumu in March", minutes=500, urls=["https://example.org/run"]
    )
    return cases, other


def test_graph_has_cohesion_burst_centrality_and_cap(factory, monkeypatch):
    owner = uuid4()
    with factory() as s:
        cases, other = story(s, owner)
        service.rebuild(s, owner)
        body = service.graph(s, owner)
    (cluster,) = body["clusters"]
    assert cluster["size"] == 3 and 0 < cluster["cohesion"] <= 1
    assert cluster["truncated"] is False
    (burst,) = cluster["bursts"]
    assert burst["count"] == 3 and "3 cases within" in burst["reason"]
    assert body["bursts"] == [burst]
    cent = {n["id"]: n["centrality"] for n in body["nodes"]}
    assert cent[str(other.id)] == 0.0
    assert all(cent[str(c.id)] > 0 for c in cases)
    monkeypatch.setattr(alg, "MAX_CLUSTER_REPORT", 2)
    with factory() as s:
        capped = service.graph(s, owner)
    (c2,) = capped["clusters"]
    assert c2["size"] == 3 and len(c2["case_ids"]) == 2 and c2["truncated"] is True


def test_related_has_burst_and_is_ordered_by_centrality(factory):
    owner = uuid4()
    with factory() as s:
        focus = add(s, owner, "Alpha topic one entirely separate wording here", minutes=0)
        quiet = add(s, owner, "Beta topic two entirely separate wording here", minutes=1)
        busy = add(s, owner, "Gamma topic three entirely separate wording here", minutes=2)
        extras = [
            add(s, owner, f"Delta{i} topic four wording unrelated here", minutes=3 + i)
            for i in range(3)
        ]
        pairs = [(focus, quiet), (focus, busy)] + [(busy, x) for x in extras]
        for x, y in pairs:
            a, b = sorted((x.id, y.id), key=str)
            s.add(
                CaseEdge(owner_id=owner, case_a_id=a, case_b_id=b, score=0.6, strength="SUGGESTED")
            )
        s.commit()
        found = service.related(s, owner, focus.id)
    assert [i["id"] for i in found["items"]] == [str(busy.id), str(quiet.id)]
    assert found["items"][0]["centrality"] > found["items"][1]["centrality"]
    assert "burst" not in found


def test_related_reports_burst(factory):
    owner = uuid4()
    with factory() as s:
        cases, _ = story(s, owner)
        service.rebuild(s, owner)
        found = service.related(s, owner, cases[0].id)
    assert found["burst"]["count"] == 3
    assert found["burst"]["reason"].startswith("This claim was checked in 3 cases")


# ------------------------------------------------------------ privacy


def test_two_accounts_with_identical_cases_never_share_anything(factory):
    alice, bob = uuid4(), uuid4()
    with factory() as s:
        a_cases, a_other = story(s, alice)
        b_cases, b_other = story(s, bob)
        service.rebuild(s, alice)
        service.rebuild(s, bob)
        ga, gb = service.graph(s, alice), service.graph(s, bob)
        mine = {str(c.id) for c in [*a_cases, a_other]}
        theirs = {str(c.id) for c in [*b_cases, b_other]}
        assert {n["id"] for n in ga["nodes"]} == mine
        assert {n["id"] for n in gb["nodes"]} == theirs
        for g, ids in ((ga, mine), (gb, theirs)):
            assert len(g["clusters"]) == 1 and len(g["bursts"]) == 1
            assert set(g["clusters"][0]["case_ids"]) <= ids
            assert set(g["bursts"][0]["case_ids"]) <= ids
            assert {x for e in g["edges"] for x in (e["source"], e["target"])} <= ids
            assert all(b["count"] == 3 for b in g["bursts"])  # not 6: no pooling
            assert g["clusters"][0]["size"] == 3
        assert ga["clusters"][0]["id"] != gb["clusters"][0]["id"]
        # Related and burst: another account's case is simply not found.
        assert service.related(s, bob, a_cases[0].id) is None
        found = service.related(s, alice, a_cases[0].id)
        assert {i["id"] for i in found["items"]} <= mine
        assert set(found["burst"]["case_ids"]) <= mine
        # Centrality is computed per owner: Bob's edges do not change Alice's values.
        before = {n["id"]: n["centrality"] for n in ga["nodes"]}
        for c in b_cases:
            for d in b_cases:
                if c.id != d.id:
                    a, b = sorted((c.id, d.id), key=str)
                    exists = (
                        s.query(CaseEdge).filter_by(owner_id=bob, case_a_id=a, case_b_id=b).first()
                    )
                    if exists:
                        exists.score = 0.99
        s.commit()
        after = {n["id"]: n["centrality"] for n in service.graph(s, alice)["nodes"]}
        assert before == after
