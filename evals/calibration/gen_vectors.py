#!/usr/bin/env python3
"""Generate confidence unit-test vectors from the reference implementation.

    python3 evals/calibration/gen_vectors.py            # writes confidence_vectors.json and prints a Markdown table
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from confidence_ref import assess  # noqa: E402


def it(i, stance, tier, group, fits=False, stale=None):
    return {"id": i, "stance": stance, "tier": tier, "group": group, "fits": fits, "stale": stale}


S, C = "SUPPORTS", "CONTRADICTS"
V = [
    ("V01 single fitting primary", "STATISTICAL", "SUPPORTED", "MEDIUM", [it("a", S, "PRIMARY", "cbk.go.ke", True)]),
    ("V02 two fitting primaries", "STATISTICAL", "SUPPORTED", "HIGH",
     [it("a", S, "PRIMARY", "cbk.go.ke", True), it("b", S, "PRIMARY", "knbs.or.ke", True)]),
    ("V03 correlated duplicate of V02 (same group)", "STATISTICAL", "SUPPORTED", "HIGH",
     [it("a", S, "PRIMARY", "cbk.go.ke", True), it("b", S, "PRIMARY", "knbs.or.ke", True),
      it("c", S, "PRIMARY", "cbk.go.ke", True), it("d", S, "REPUTABLE_REPORTING", "knbs.or.ke")]),
    ("V04 three independent primaries", "STATISTICAL", "SUPPORTED", "HIGH",
     [it(f"p{k}", S, "PRIMARY", f"g{k}", True) for k in range(3)]),
    ("V05 single reference (settled fact)", "SETTLED_FACT", "SUPPORTED", "MEDIUM", [it("a", S, "AUTHORITATIVE_REFERENCE", "britannica.com")]),
    ("V06 two reference works", "SETTLED_FACT", "SUPPORTED", "HIGH",
     [it("a", S, "AUTHORITATIVE_REFERENCE", "britannica.com"), it("b", S, "AUTHORITATIVE_REFERENCE", "owner:wikimedia")]),
    ("V07 two reputable outlets", "CHECKABLE_EVENT", "SUPPORTED", "MEDIUM",
     [it("a", S, "REPUTABLE_REPORTING", "nation.africa"), it("b", S, "REPUTABLE_REPORTING", "bbc.com")]),
    ("V08 fitting primary vs one reputable outlet", "STATISTICAL", "SUPPORTED", "MEDIUM",
     [it("a", S, "PRIMARY", "cbk.go.ke", True), it("b", C, "REPUTABLE_REPORTING", "nation.africa")]),
    ("V09 contradicted by two primaries", "STATISTICAL", "CONTRADICTED", "HIGH",
     [it("a", C, "PRIMARY", "who.int", True), it("b", C, "PRIMARY", "health.go.ke", True)]),
    ("V10 conflicting fitting primaries", "STATISTICAL", "INSUFFICIENT_EVIDENCE", "LOW",
     [it("a", S, "PRIMARY", "cbk.go.ke", True), it("b", C, "PRIMARY", "knbs.or.ke", True)]),
    ("V11 stale statistic (single primary)", "STATISTICAL", "INSUFFICIENT_EVIDENCE", "LOW",
     [it("a", S, "PRIMARY", "knbs.or.ke", True, True)]),
    ("V12 stale primary plus fresh reputable", "STATISTICAL", "PARTLY_TRUE", "MEDIUM",
     [it("a", S, "PRIMARY", "knbs.or.ke", True, True), it("b", S, "REPUTABLE_REPORTING", "nation.africa")]),
    ("V13 all-unknown tiers (two sites)", "CHECKABLE_EVENT", "INSUFFICIENT_EVIDENCE", "LOW",
     [it("a", S, "UNKNOWN", "blog-a.example"), it("b", S, "UNKNOWN", "blog-b.example")]),
    ("V14 unknown corroborating a reputable outlet", "CHECKABLE_EVENT", "SUPPORTED", "MEDIUM",
     [it("a", S, "REPUTABLE_REPORTING", "nation.africa"), it("b", S, "UNKNOWN", "blog-b.example")]),
    ("V15 no eligible evidence", "CHECKABLE_EVENT", "INSUFFICIENT_EVIDENCE", "LOW",
     [it("a", "CONTEXT", "PRIMARY", "cbk.go.ke", True), it("b", S, "FACT_CHECK", "pesacheck.org")]),
    ("V16 same group both stances, contradiction ties", "CHECKABLE_EVENT", "INSUFFICIENT_EVIDENCE", "LOW",
     [it("a", S, "REPUTABLE_REPORTING", "nation.africa"), it("b", C, "REPUTABLE_REPORTING", "nation.africa")]),
    ("V17 SUPPORTED label but net contradiction (conflict case)", "CHECKABLE_EVENT", "SUPPORTED", "MEDIUM",
     [it("a", S, "PRIMARY", "cbk.go.ke", True)] + [it(f"c{k}", C, "REPUTABLE_REPORTING", f"o{k}.example") for k in range(3)]),
    ("V18 opposite: lone stronger group first listed (order independence)", "STATISTICAL", "SUPPORTED", "MEDIUM",
     [it("b", C, "REPUTABLE_REPORTING", "nation.africa"), it("a", S, "PRIMARY", "cbk.go.ke", True)]),
    ("V19 primary not fitting the topic", "STATISTICAL", "SUPPORTED", "MEDIUM",
     [it("a", S, "PRIMARY", "unrelated.go.ke", False), it("b", S, "REPUTABLE_REPORTING", "nation.africa")]),
]


def main() -> int:
    out, rows = [], []
    for name, ctype, verdict, label, items in V:
        r = assess(items, verdict, label)
        out.append({"name": name, "claim_type": ctype, "verdict": verdict, "confidence_label": label, "items": items,
                    "expected": {"score": r.score, "p_true": round(r.p_true, 2), "interval": r.interval,
                                 "groups_for": r.groups_for, "groups_against": r.groups_against,
                                 "L": round(r.L, 3), "unclamped_settled": round(r.settled_raw, 1),
                                 "interval_v2_proposed": r.interval_v2,
                                 "drivers": r.drivers}})
        score = "null" if r.score is None else r.score
        rows.append(f"| {name} | {verdict}/{label} | {r.groups_for}/{r.groups_against} | {r.L:+.3f} | {r.p_true:.2f} | "
                    f"{r.settled_raw:.1f} | **{score}** | [{r.interval[0]:.2f}, {r.interval[1]:.2f}] | "
                    f"[{r.interval_v2[0]:.2f}, {r.interval_v2[1]:.2f}] |")
    (Path(__file__).parent / "confidence_vectors.json").write_text(json.dumps(out, indent=2) + "\n")
    print("| Vector | Verdict/label | groups for/against | L | p_true | unclamped | score | interval (v1, as coded) | interval (v2, proposed) |")
    print("|---|---|---|---|---|---|---|---|---|")
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
