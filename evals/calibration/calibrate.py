#!/usr/bin/env python3
"""Calibration check for the confidence score against labelled eval claims.

Offline, no network, no DB. Reads claim sets (golden_claims.json / kenya_claims.json) and
prediction files written by evals/capture.py. For every decided finding it recomputes the score
from the stored evidence with the reference implementation (confidence_ref.py), and reports:

  * reliability table (score bins vs observed rate of the label being right)
  * Brier score and expected calibration error (ECE) for "label is right"
  * the same for p_true against the expected direction (SUPPORTED=1, CONTRADICTED=0)

It refuses to claim calibration below MIN_DECIDED decided cases and says so. It never fabricates
numbers: with no predictions it prints the label inventory and the sample size still needed.

    python3 evals/calibration/calibrate.py --set evals/kenya_claims.json --predictions evals/runs/kenya-X.json
    python3 evals/calibration/calibrate.py --inventory           # what ground truth exists
    python3 evals/calibration/calibrate.py --selftest            # checks the metric code on synthetic draws
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from confidence_ref import assess  # noqa: E402

EVALS = Path(__file__).resolve().parents[1]
DECIDED = {"SUPPORTED", "CONTRADICTED"}
MIN_DECIDED = 200  # about 40 per bin over 5 bins; see needed_n()
BINS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.0001)]


def needed_n(half_width: float = 0.10, z: float = 1.2816, p: float = 0.5) -> int:
    """Cases per bin so an 80% interval on a bin's observed rate is +-half_width at worst."""
    return math.ceil(z * z * p * (1 - p) / half_width**2)


def wilson(k: int, n: int, z: float = 1.2816) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    ph = k / n
    d = 1 + z * z / n
    c = ph + z * z / (2 * n)
    m = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))
    return ((c - m) / d, (c + m) / d)


FULL_BINS = [(i / 5, (i + 1) / 5 if i < 4 else 1.0001) for i in range(5)]


def reliability(pairs: list[tuple[float, int]], bins=BINS) -> dict:
    """pairs: (predicted probability that the outcome is 1, outcome in {0,1})."""
    rows, ece = [], 0.0
    n = len(pairs)
    for lo, hi in bins:
        sel = [(x, y) for x, y in pairs if lo <= x < hi]
        if not sel:
            rows.append({"bin": f"{lo:.1f}-{min(hi, 1.0):.1f}", "n": 0})
            continue
        conf = sum(x for x, _ in sel) / len(sel)
        acc = sum(y for _, y in sel) / len(sel)
        lo_ci, hi_ci = wilson(sum(y for _, y in sel), len(sel))
        ece += len(sel) / n * abs(conf - acc)
        rows.append({"bin": f"{lo:.1f}-{min(hi, 1.0):.1f}", "n": len(sel), "mean_conf": conf,
                     "observed": acc, "ci80": [lo_ci, hi_ci]})
    brier = sum((x - y) ** 2 for x, y in pairs) / n if n else float("nan")
    return {"n": n, "brier": brier, "ece": ece if n else float("nan"), "rows": rows}


def signals_for(stored: dict, claim_id: str | None) -> list[dict]:
    """Evidence items of one claim as confidence_ref items, from a stored /results payload."""
    linked: dict[str, str] = {}
    for link in stored.get("claim_evidence", []) or []:
        if claim_id is None or str(link.get("claim_id")) == str(claim_id):
            linked[str(link.get("evidence_id"))] = link.get("relationship", "")
    items = []
    for ev in stored.get("evidence", []) or []:
        eid = str(ev.get("id"))
        stance = linked.get(eid) or ev.get("stance")
        src = ev.get("source") or {}
        items.append({
            "id": eid, "stance": stance, "tier": ev.get("source_tier") or "UNKNOWN",
            "group": ev.get("independence_group_id"),
            "retrieved": src.get("retrieval_status", "RETRIEVED") == "RETRIEVED" and bool(src or ev.get("media_asset")),
            "fits": bool(ev.get("authority_fits_claim", False)),  # not stored today: see doc
            "stale": ev.get("is_stale"),
        })
    return items


def collect(cases: list[dict], preds: dict[str, dict]) -> tuple[list, list, dict]:
    label_pairs, p_pairs, info = [], [], Counter()
    for case in cases:
        rec = preds.get(case["id"])
        if not rec or rec.get("error") or rec.get("outcome") == "CLARIFY":
            info["no_prediction"] += 1
            continue
        stored = rec.get("stored_result") or {}
        findings = stored.get("findings") or []
        if not findings:
            info["no_finding"] += 1
            continue
        f = findings[0]
        verdict, label = f.get("status"), f.get("confidence")
        if verdict not in DECIDED:
            info["undecided_not_scored"] += 1
            continue
        claim_id = f.get("claim_id")
        res = assess(signals_for(stored, claim_id), verdict, label if label in ("HIGH", "MEDIUM", "LOW") else None,
                     intervals=False)
        if res.score is None:
            info["no_score"] += 1
            continue
        expected = case["expected_verdict"]
        if case.get("label_status") == "draft_needs_review":
            info["draft_label"] += 1
        label_pairs.append((res.score / 100.0, int(verdict == expected)))
        if expected in DECIDED:
            p_pairs.append((res.p_true, int(expected == "SUPPORTED")))
        info["scored"] += 1
        stored_detail = f.get("confidence_detail")
        if stored_detail and stored_detail.get("score") is not None and stored_detail["score"] != res.score:
            info["backend_score_differs_from_reference"] += 1
    return label_pairs, p_pairs, info


def render(title: str, rel: dict) -> list[str]:
    out = [f"### {title}", "", f"n = {rel['n']}, Brier = {rel['brier']:.3f}, ECE = {rel['ece']:.3f}" if rel["n"] else "n = 0 (nothing to score)", ""]
    if rel["n"]:
        out += ["| score bin | n | mean predicted | observed | 80% interval |", "|---|---:|---:|---:|---|"]
        for r in rel["rows"]:
            if r["n"]:
                out.append(f"| {r['bin']} | {r['n']} | {r['mean_conf']:.2f} | {r['observed']:.2f} | [{r['ci80'][0]:.2f}, {r['ci80'][1]:.2f}] |")
            else:
                out.append(f"| {r['bin']} | 0 | | | |")
    return out + [""]


def inventory() -> list[str]:
    out = ["## Ground truth inventory", "", "| set | cases | SUPPORTED | CONTRADICTED | PARTLY_TRUE | INSUFFICIENT | NOT_VERIFIABLE | CLARIFY | draft labels |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    decided = 0
    for name in ("golden_claims.json", "kenya_claims.json"):
        data = json.loads((EVALS / name).read_text())
        c = Counter(x["expected_verdict"] for x in data)
        drafts = sum(x.get("label_status") == "draft_needs_review" for x in data)
        decided += c["SUPPORTED"] + c["CONTRADICTED"]
        out.append(f"| {name} | {len(data)} | {c['SUPPORTED']} | {c['CONTRADICTED']} | {c['PARTLY_TRUE']} | {c['INSUFFICIENT_EVIDENCE']} | {c['NOT_VERIFIABLE']} | {c['CLARIFY']} | {drafts} |")
    k = needed_n()
    out += ["", f"Decided-direction labels available (SUPPORTED + CONTRADICTED, both sets): **{decided}**.",
            f"Cases per bin for an 80% interval of +-10 points at worst: **{k}**; over 5 bins that is about {5 * k} decided cases "
            f"(MIN_DECIDED = {MIN_DECIDED}).",
            f"Even if every labelled decided claim were captured and scored, {decided} < {MIN_DECIDED}: calibration cannot be "
            "established from these sets alone. Predictions on them can sanity-check the machinery, not calibrate it.", ""]
    return out


def selftest() -> list[str]:
    rng = random.Random(1)
    out = ["## Self-test of the metric code (synthetic draws, NOT model accuracy)", ""]
    for name, shift in (("outcomes drawn at the stated probability (calibrated by construction)", 0.0),
                        ("true rate 0.15 below the stated probability (overconfident by construction)", 0.15)):
        pairs = []
        for _ in range(5000):
            x = rng.uniform(0.5, 1.0)
            pairs.append((x, int(rng.random() < max(0.0, x - shift))))
        rel = reliability(pairs)
        out.append(f"- {name}: n={rel['n']}, ECE={rel['ece']:.3f}, Brier={rel['brier']:.3f}")
    return out + [""]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", type=Path, action="append")
    ap.add_argument("--predictions", type=Path, action="append")
    ap.add_argument("--inventory", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--report", type=Path)
    args = ap.parse_args()
    lines = ["# Confidence calibration report", ""]
    lines += inventory()
    if args.selftest:
        lines += selftest()
    if args.set and args.predictions:
        cases = [c for s in args.set for c in json.loads(s.read_text())]
        preds: dict[str, dict] = {}
        for p in args.predictions:
            preds.update(json.loads(p.read_text()) if p.suffix == ".json" else {})
        if isinstance(preds, list):  # tolerate list-of-records
            preds = {r["id"]: r for r in preds}
        label_pairs, p_pairs, info = collect(cases, preds)
        lines += ["## Result", "", f"Counts: {dict(info)}", ""]
        lines += render("Is the decided label right? (score/100 vs verdict == expected)", reliability(label_pairs))
        lines += render("Direction: p_true vs expected SUPPORTED(1)/CONTRADICTED(0)", reliability(p_pairs, FULL_BINS))
        if len(label_pairs) < MIN_DECIDED:
            lines += [f"**Not enough data to calibrate**: {len(label_pairs)} scored decided findings, need about {MIN_DECIDED}. "
                      "Treat the table as a smoke test of the pipeline, not as evidence that the score is calibrated. "
                      "No adjustment of reliabilities is justified by it.", ""]
        if info["draft_label"]:
            lines += [f"{info['draft_label']} of the scored cases have draft labels awaiting editor review.", ""]
    elif not args.inventory and not args.selftest:
        lines += ["## Result", "", "No predictions supplied (and none exist in the repository: `evals/runs/` is absent and "
                  "`evals/RESULTS.md` records 0 of 42 predictions). Nothing was scored; no accuracy or calibration figure is reported.", ""]
    text = "\n".join(lines)
    print(text)
    if args.report:
        args.report.write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
