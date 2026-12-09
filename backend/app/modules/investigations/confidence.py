"""Numeric confidence for a finding: a log-odds model over independent source groups.

Pure and deterministic. The verdict label stays owned by ``verdict_policy``; this module only
describes how settled the retrieved evidence is and never contradicts the label. A score is a
description of the evidence, not a statement that the claim is true.

Method ``logodds-v1`` (see docs/architecture/algorithms/CONTRACT.md section 1):

1. Keep retrieved items that take a side (SUPPORTS or CONTRADICTS) from tiers that can count.
2. Collapse items by independence group; a group keeps only its strongest item.
3. Group weight is the log-likelihood ratio ``ln(r / (1 - r))`` for the tier reliability ``r``
   (halved for a stale statistic).
4. ``L`` = supporting weight minus contradicting weight, ``P(true) = 1 / (1 + e^-L)``.
5. Score = ``50 + (100 * max(P_agree, 0.5) - 50) * min(1, groups / 2)``, kept inside the band of
   the HIGH / MEDIUM / LOW label. ``P_agree`` is P(true) for SUPPORTED, 1 - P(true) for
   CONTRADICTED and the larger of the two otherwise.
6. Interval = 80% credible interval of Beta(1 + support, 1 + contradict), where each group
   counts ``weight / ln(0.95 / 0.05)`` pseudo-observations (a top-tier group counts as one).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.modules.investigations.verdict_policy import (
    CONTEXT_ONLY_TIERS,
    EvidenceSignal,
    assess_verdict,
)

METHOD = "logodds-v1"

_RELIABILITY = {
    "AUTHORITATIVE_REFERENCE": 0.90,
    "REPUTABLE_REPORTING": 0.80,
    "UNKNOWN": 0.60,
}
_PRIMARY_FITS = 0.95
_PRIMARY_OTHER = 0.80
# Tiers the contract does not rate (for example a news aggregator) are treated as unknown.
_DEFAULT_RELIABILITY = 0.60
_STALE_FACTOR = 0.5
_REFERENCE_WEIGHT = math.log(_PRIMARY_FITS / (1 - _PRIMARY_FITS))
_CREDIBLE_MASS = 0.80
_MAX_DRIVERS = 5

# Score bands per label. The score is moved into the band of the label it accompanies.
_BANDS = {"HIGH": (80, 100), "MEDIUM": (60, 79), "LOW": (0, 59)}

_NO_NUMBER_VERDICTS = frozenset({"INSUFFICIENT_EVIDENCE", "NOT_VERIFIABLE"})

_TIER_WORDS = {
    "PRIMARY_FIT": "an official source on this topic",
    "PRIMARY": "an official source that is not specific to this topic",
    "AUTHORITATIVE_REFERENCE": "a reference work",
    "REPUTABLE_REPORTING": "a reputable news outlet",
}


@dataclass(frozen=True)
class ConfidenceDetail:
    score: int | None
    interval: tuple[float, float] | None
    p_true: float | None
    groups_for: int
    groups_against: int
    drivers: list[dict[str, object]] = field(default_factory=list)
    method: str = METHOD

    def to_dict(self) -> dict[str, object]:
        """JSON-safe form stored on the finding and returned by the API."""
        return {
            "score": self.score,
            "interval": list(self.interval) if self.interval is not None else None,
            "p_true": self.p_true,
            "groups_for": self.groups_for,
            "groups_against": self.groups_against,
            "drivers": [dict(driver) for driver in self.drivers],
            "method": self.method,
        }


@dataclass(frozen=True)
class _Group:
    group: str
    direction: str
    weight: float
    tier: str
    fits: bool
    stale: bool
    evidence_id: str


def _item_weight(item: EvidenceSignal) -> float:
    if item.source_tier == "PRIMARY":
        reliability = _PRIMARY_FITS if item.authority_fits_claim else _PRIMARY_OTHER
    else:
        reliability = _RELIABILITY.get(item.source_tier, _DEFAULT_RELIABILITY)
    weight = math.log(reliability / (1 - reliability))
    return weight * _STALE_FACTOR if item.is_stale is True else weight


def _collapse(evidence: list[EvidenceSignal]) -> list[_Group]:
    """One entry per independence group: its strongest item (contradiction wins a tie)."""
    best: dict[str, _Group] = {}
    for item in evidence:
        if (
            not item.retrieved
            or item.source_tier in CONTEXT_ONLY_TIERS
            or item.stance not in {"SUPPORTS", "CONTRADICTS"}
            or not item.independence_group_id
            or item.independence_group_id == "unknown"
        ):
            continue
        candidate = _Group(
            group=item.independence_group_id,
            direction=item.stance,
            weight=_item_weight(item),
            tier=item.source_tier,
            fits=item.authority_fits_claim,
            stale=item.is_stale is True,
            evidence_id=item.evidence_id,
        )
        current = best.get(candidate.group)
        if current is None or _stronger(candidate, current):
            best[candidate.group] = candidate
    return sorted(best.values(), key=lambda g: (-g.weight, g.group))


def _stronger(first: _Group, second: _Group) -> bool:
    """True if ``first`` should replace ``second`` in its group.

    Ties go to a contradiction, then to the smaller evidence id, so the outcome never depends
    on input order.
    """
    one = (round(first.weight, 12), first.direction == "CONTRADICTS")
    two = (round(second.weight, 12), second.direction == "CONTRADICTS")
    if one != two:
        return one > two
    return first.evidence_id < second.evidence_id


def _driver_text(group: _Group) -> str:
    key = "PRIMARY_FIT" if group.tier == "PRIMARY" and group.fits else group.tier
    kind = _TIER_WORDS.get(key, "a source we could not rate")
    if group.weight >= 2.5:
        strength = "strongly"
    elif group.weight >= 1.5:
        strength = "moderately"
    else:
        strength = "weakly"
    verb = "supports" if group.direction == "SUPPORTS" else "contradicts"
    text = f"{group.group}, {kind}, {strength} {verb} the claim."
    if group.stale:
        text += " Its figures may be out of date, so it counts for less."
    return text


def _driver(group: _Group) -> dict[str, object]:
    return {
        "group": group.group,
        "direction": group.direction,
        "weight": round(group.weight, 2),
        "tier": group.tier,
        "text": _driver_text(group),
    }


def _betainc(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(log_front) * _beta_cf(a, b, x) / a
    return 1.0 - math.exp(log_front) * _beta_cf(b, a, 1.0 - x) / b


def _beta_cf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    result = d
    for m in range(1, 300):
        m2 = 2 * m
        numerator = m * (b - m) * x / ((a + m2 - 1.0) * (a + m2))
        d = 1.0 + numerator * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + numerator / c
        c = c if abs(c) > tiny else tiny
        result *= d * c
        numerator = -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1.0))
        d = 1.0 + numerator * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + numerator / c
        c = c if abs(c) > tiny else tiny
        change = d * c
        result *= change
        if abs(change - 1.0) < 1e-12:
            break
    return result


def _beta_quantile(a: float, b: float, q: float) -> float:
    low, high = 0.0, 1.0
    for _ in range(80):
        mid = (low + high) / 2.0
        if _betainc(a, b, mid) < q:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def _credible_interval(support: float, contradict: float) -> tuple[float, float]:
    a, b = 1.0 + support, 1.0 + contradict
    tail = (1.0 - _CREDIBLE_MASS) / 2.0
    return (
        round(_beta_quantile(a, b, tail), 2),
        round(_beta_quantile(a, b, 1.0 - tail), 2),
    )


def _logistic(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1.0 + exp)


def _band_clamp(score: int, label: str) -> int:
    low, high = _BANDS.get(label, _BANDS["LOW"])
    return max(low, min(high, score))


def score_confidence(
    claim_type: str,
    verdict: str,
    evidence: list[EvidenceSignal],
    *,
    confidence_label: str | None = None,
) -> ConfidenceDetail:
    """Describe how settled the evidence is for one claim.

    ``confidence_label`` is the HIGH / MEDIUM / LOW label shown with the verdict. When it is
    not given it is derived from the verdict policy, so the number and label always agree.
    """
    groups = _collapse(evidence)
    support = [g for g in groups if g.direction == "SUPPORTS"]
    against = [g for g in groups if g.direction == "CONTRADICTS"]
    drivers = [_driver(g) for g in groups[:_MAX_DRIVERS]]

    if verdict in _NO_NUMBER_VERDICTS or not groups:
        return ConfidenceDetail(None, None, None, len(support), len(against), drivers)

    label = confidence_label or assess_verdict(claim_type, verdict, evidence).confidence
    log_odds = sum(g.weight for g in support) - sum(g.weight for g in against)
    p_true = _logistic(log_odds)
    if verdict == "SUPPORTED":
        agree = p_true
    elif verdict == "CONTRADICTED":
        agree = 1.0 - p_true
    else:
        agree = max(p_true, 1.0 - p_true)
    coverage = min(1.0, len(groups) / 2.0)
    raw = 50.0 + (100.0 * max(agree, 0.5) - 50.0) * coverage
    score = _band_clamp(int(round(raw)), label)
    interval = _credible_interval(
        sum(g.weight for g in support) / _REFERENCE_WEIGHT,
        sum(g.weight for g in against) / _REFERENCE_WEIGHT,
    )
    return ConfidenceDetail(
        score=score,
        interval=interval,
        p_true=round(p_true, 2),
        groups_for=len(support),
        groups_against=len(against),
        drivers=drivers,
    )
