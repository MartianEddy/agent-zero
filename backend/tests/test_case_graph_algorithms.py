"""Pure algorithm tests: no database."""

import math
import time

from app.modules.case_graph import algorithms as alg


def case(cid, claim, urls=(), claim_type="CHECKABLE_EVENT"):
    return alg.extract_features(cid, [claim], urls, claim_type)


def test_canonical_url_strips_noise():
    assert (
        alg.canonical_url("HTTPS://www.CBK.go.ke/rates/?utm_source=x&b=2&a=1#top")
        == "cbk.go.ke/rates?a=1&b=2"
    )
    assert alg.canonical_url("cbk.go.ke/rates/") == "cbk.go.ke/rates"
    assert alg.canonical_url("") is None
    assert alg.canonical_url("not a url") is None
    assert alg.domain_of("cbk.go.ke/rates?a=1") == "cbk.go.ke"


def test_shingles():
    assert set(alg.shingles_of("The Central Bank cut the rate")) == {
        "the central bank",
        "central bank cut",
        "bank cut the",
        "cut the rate",
    }
    assert set(alg.shingles_of("rate cut")) == {"rate cut"}
    assert not alg.shingles_of("rate")


def test_entities():
    found = alg.extract_entities(
        "Central Bank of Kenya says KRA and Safaricom agreed. Viral message about Nairobi Hospital"
    )
    assert "central bank of kenya" in found
    assert "kra" in found
    assert "safaricom" in found
    assert "nairobi hospital" in found
    assert "viral" not in found
    # a lone capitalised first word is grammar, not an entity
    assert "yesterday" not in alg.extract_entities("Yesterday the minister spoke")


def test_noisy_or_matches_contract_formula():
    values = {"shared_url": 0.5, "claim_sim": 0.4}
    expected = 1 - (1 - 0.9 * 0.5) * (1 - 0.9 * 0.4)
    assert math.isclose(alg.noisy_or(values), expected)
    assert alg.noisy_or({}) == 0.0
    assert alg.noisy_or({k: 1.0 for k in alg.LAMBDA}) < 1.0


def test_thresholds():
    assert alg.strength_of(0.34) is None
    assert alg.strength_of(0.35) == "SUGGESTED"
    assert alg.strength_of(0.7) == "STRONG"


def test_related_cases_found_with_reasons():
    a = case(
        "a",
        "Central Bank of Kenya has banned mobile loans from Safaricom",
        ["https://www.cbk.go.ke/notice/12?utm_source=wa"],
    )
    b = case(
        "b",
        "Is it true Central Bank of Kenya has banned mobile loans from Safaricom",
        ["https://cbk.go.ke/notice/12"],
    )
    c = case("c", "Kisumu hosts the marathon in March", ["https://example.org/run"])
    edges = alg.score_pairs([a, b, c])
    assert len(edges) == 1
    edge = edges[0]
    assert {edge.a, edge.b} == {"a", "b"}
    assert edge.strength == "STRONG"
    kinds = [r.kind for r in edge.reasons]
    assert "shared_url" in kinds and "claim_sim" in kinds and "entity_overlap" in kinds
    # the shared page already counts as a shared URL, so its domain is not scored again
    assert "shared_domain" not in kinds
    url_reason = next(r for r in edge.reasons if r.kind == "shared_url")
    assert "cbk.go.ke/notice/12" in url_reason.text
    assert all(r.text and 0 <= r.value <= 1 for r in edge.reasons)


def test_domain_alone_is_weak_and_capped():
    a = case("a", "Maize prices rose sharply", ["https://knbs.or.ke/report-a"])
    b = case("b", "Teachers strike enters second week", ["https://knbs.or.ke/report-b"])
    edge = next(iter(alg.score_pairs([a, b], threshold=0.0)))
    kinds = {r.kind: r.value for r in edge.reasons}
    assert kinds["shared_domain"] <= alg.DOMAIN_CAP
    assert edge.score <= alg.LAMBDA["shared_domain"] * alg.DOMAIN_CAP + 1e-9
    assert not alg.score_pairs([a, b])  # below the 0.35 line, so not suggested


def test_ubiquitous_features_are_ignored():
    cases = [
        case(f"c{i}", f"Unique topic number {i} alpha{i} beta{i}", ["https://news.com/x"])
        for i in range(30)
    ]
    cases += [case("d", "Something else entirely different", ["https://news.com/x"])]
    index = alg.build_index(cases)
    assert "news.com/x" in index.dropped["url"]
    assert alg.score_pairs(cases) == []


def test_focus_matches_full_run_for_that_case():
    cases = [
        case("a", "Kenya Power announces tariff change for households", ["https://kplc.co.ke/t"]),
        case(
            "b",
            "Kenya Power announces tariff change for households today",
            ["https://kplc.co.ke/t"],
        ),
        case("c", "Kenya Power announces tariff change for households", ["https://kplc.co.ke/t"]),
        case("d", "Unrelated football result", []),
    ]
    full = alg.score_pairs(cases)
    only_b = alg.score_pairs(cases, focus="b")
    assert {(e.a, e.b) for e in only_b} == {(e.a, e.b) for e in full if "b" in (e.a, e.b)}
    assert alg.score_pairs(cases, focus="missing") == []


def test_clusters_union_find_and_label():
    edges = [
        alg.Edge("a", "b", 0.8, "STRONG", (alg.Reason("shared_url", 0.9, "t", ("cbk.go.ke/n",)),)),
        alg.Edge(
            "b", "c", 0.5, "SUGGESTED", (alg.Reason("shared_domain", 0.5, "t", ("cbk.go.ke",)),)
        ),
        alg.Edge("x", "y", 0.5, "SUGGESTED", ()),
    ]
    groups = alg.clusters(["a", "b", "c", "x", "y", "z"], edges)
    assert [g.case_ids for g in groups] == [("a", "b", "c"), ("x", "y")]
    assert groups[0].label == "cbk.go.ke"
    assert groups[1].label == "Related claims"
    assert all(g.id.startswith("c-") for g in groups)


def test_scaling_is_not_quadratic():
    """Cases sharing nothing must cost about linear time, not n^2."""

    def build(n):
        return [
            case(
                f"{i:06d}",
                f"topic{i} word{i} thing{i} number{i} extra{i} story{i}",
                [f"https://site{i}.example/p{i}"],
            )
            for i in range(n)
        ]

    small, large = build(500), build(4000)
    t0 = time.perf_counter()
    alg.score_pairs(small)
    t_small = time.perf_counter() - t0
    t0 = time.perf_counter()
    assert alg.score_pairs(large) == []
    t_large = time.perf_counter() - t0
    # 8x the cases; a quadratic scan would be 64x. Allow generous slack for noisy machines.
    assert t_large < max(t_small, 0.02) * 30
