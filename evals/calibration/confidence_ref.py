"""Reference implementation of the contract confidence formula ("logodds-v1").

Written independently of backend/app/modules/investigations/confidence.py so the two can be
compared. Pure standard library. Parameters are the ones fixed in
docs/architecture/algorithms/confidence-model.md.

Item dict keys: id, stance (SUPPORTS|CONTRADICTS|CONTEXT|UNRELATED), tier, group,
retrieved (default True), fits (authority_fits_claim, default False), stale (True|False|None).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from betafn import beta_ppf

# Contract section 1, step 1.
RELIABILITY = {
    "PRIMARY_FITS": 0.95,
    "PRIMARY": 0.80,
    "AUTHORITATIVE_REFERENCE": 0.90,
    "REPUTABLE_REPORTING": 0.80,
    "UNKNOWN": 0.60,
    # Not in the contract table; see CONTRACT.md change request (design, 2026-10-29).
    "SECONDARY_AGGREGATOR": 0.60,
}
CONTEXT_ONLY_TIERS = {"UNVERIFIED_SOCIAL", "FACT_CHECK"}
STALE_FACTOR = 0.5
FULL_COVERAGE_GROUPS = 2.0  # coverage factor c = min(1, groups_total / 2)
BETA_UNIT = math.log(0.95 / 0.05)  # a top-tier group (r = 0.95) is one Beta pseudo-observation
BANDS = {"HIGH": (80, 100), "MEDIUM": (60, 79), "LOW": (0, 59)}
Z80 = 1.2815515655446004  # 90th percentile of N(0,1) -> 80% two-sided interval
S_PRIOR = math.pi / math.sqrt(3.0)  # sd of Logistic(0,1) = uniform prior on p
NULL_SCORE_LABELS = {"INSUFFICIENT_EVIDENCE", "NOT_VERIFIABLE"}  # verdicts that get no number


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def item_weight(item: dict) -> float | None:
    """Log-likelihood ratio of one eligible item, or None when the item is not eligible."""
    if not item.get("retrieved", True):
        return None
    if item["tier"] in CONTEXT_ONLY_TIERS:
        return None
    if item["stance"] not in ("SUPPORTS", "CONTRADICTS"):
        return None
    group = item.get("group")
    if not group or group == "unknown":
        return None
    tier = item["tier"]
    if tier == "PRIMARY":
        key = "PRIMARY_FITS" if item.get("fits") else "PRIMARY"
    else:
        key = tier if tier in RELIABILITY else "UNKNOWN"
    r = RELIABILITY[key]
    w = math.log(r / (1.0 - r))
    if item.get("stale") is True:
        w *= STALE_FACTOR
    return w


@dataclass
class Result:
    score: int | None
    p_true: float
    interval: list[float]
    interval_v2: list[float]
    groups_for: int
    groups_against: int
    L: float
    n_eff: float
    coverage: float
    settled_raw: float
    drivers: list[dict] = field(default_factory=list)
    note: str = ""


def collapse(items: list[dict]) -> dict[str, dict]:
    """One winner per independence group: highest weight; a tie goes to CONTRADICTS, then id."""
    winners: dict[str, dict] = {}
    for item in items:
        w = item_weight(item)
        if w is None:
            continue
        cand = {"group": item["group"], "stance": item["stance"], "tier": item["tier"], "w": w,
                "id": str(item.get("id", ""))}
        cur = winners.get(item["group"])
        if cur is None:
            winners[item["group"]] = cand
            continue
        def key(x: dict) -> tuple:
            return (round(x["w"], 12), x["stance"] == "CONTRADICTS")

        if key(cand) > key(cur) or (key(cand) == key(cur) and cand["id"] < cur["id"]):
            winners[item["group"]] = cand
    return winners


def assess(items: list[dict], verdict: str | None = None, label: str | None = None, *,
           intervals: bool = True) -> Result:
    """verdict: SUPPORTED/CONTRADICTED/...; label: HIGH/MEDIUM/LOW (band the score is clamped to).

    With verdict None the score is the unclamped, direction-free settledness 50+(100*max(P,1-P)-50)*c.
    """
    groups = collapse(items)
    plus = [g for g in groups.values() if g["stance"] == "SUPPORTS"]
    minus = [g for g in groups.values() if g["stance"] == "CONTRADICTS"]
    s_sum = sum(g["w"] for g in plus)
    c_sum = sum(g["w"] for g in minus)
    L = s_sum - c_sum
    p = sigmoid(L)
    n_groups = len(groups)
    n_eff = float(n_groups)
    coverage = min(1.0, n_groups / FULL_COVERAGE_GROUPS)
    if verdict == "SUPPORTED":
        agree = p
    elif verdict == "CONTRADICTED":
        agree = 1.0 - p
    else:
        agree = max(p, 1.0 - p)
    settled = 50.0 + (100.0 * max(agree, 0.5) - 50.0) * coverage
    interval = interval_v2 = [float("nan")] * 2
    if intervals:
        a = 1.0 + s_sum / BETA_UNIT
        b = 1.0 + c_sum / BETA_UNIT
        interval = [round(beta_ppf(0.1, a, b), 2), round(beta_ppf(0.9, a, b), 2)]
        s = S_PRIOR / math.sqrt(1.0 + n_eff)
        interval_v2 = [round(sigmoid(L - Z80 * s), 2), round(sigmoid(L + Z80 * s), 2)]
    score: int | None = None
    note = ""
    if verdict in NULL_SCORE_LABELS or not groups:
        note = "no number"
    else:
        score = int(round(settled))  # Python round(), same as the backend (half to even)
        if label in BANDS:
            lo, hi = BANDS[label]
            score = max(lo, min(hi, score))
    drivers = sorted(
        ({"group": g["group"], "direction": g["stance"], "weight": round(g["w"], 2), "tier": g["tier"]}
         for g in groups.values()),
        key=lambda d: (-d["weight"], d["group"]),
    )
    return Result(score, p, interval, interval_v2, len(plus), len(minus), L, n_eff, coverage,
                  settled, drivers, note)
