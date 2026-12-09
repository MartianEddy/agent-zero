"""Aggregates only. Nothing here returns an owner id, a reference, a case id or free text.

Rule (K = 5): a bucket is shown only when it holds at least K cases from at least K distinct
accounts. Smaller buckets are merged into ``other``. When ``other`` itself is still smaller
than K, the smallest shown bucket is merged into it until it is large enough, so nobody can
recover a small count by subtracting the shown buckets from the total. A claim is listed as
"in circulation" only when at least K cases from at least K distinct accounts carry the same
normalised claim in the window.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.case_graph.algorithms import claim_key
from app.modules.elections import detect_election_topic
from app.modules.investigations.models import Claim, Finding, Investigation

K = 5
MIN_DAYS, MAX_DAYS = 1, 365
MAX_CASES = 50_000
MAX_KEY_CHARS = 200
OTHER = "other"

_SW = frozenset(
    "na ya wa kwa ni katika kuwa hii huu hiyo sana kama lakini pia wao yeye kila hawa "
    "alisema amesema serikali watu mtu nini gani ngapi lini wapi kwamba sasa leo kesho "
    "jana uchaguzi kura matokeo habari kweli uongo je ndiyo hapana tafadhali wamesema "
    "ameshinda imetangaza".split()
)
_EN = frozenset(
    "the is are was were of to and in that this has have for with will from on by "
    "it be not as at an or its their been said says".split()
)
_WORD = re.compile(r"[a-z']+")
# A claim key that carries something personal is never listed.
_PERSONAL = re.compile(
    r"\d[\d\s-]{5,}\d|\+\d|@|\bhttps?\b|\bwww\b|\.co\.|\.com|\.org|t\.me|wa\.me", re.I
)


def guess_language(text: str) -> str:
    """ "en", "sw", "mixed" (both in one message, which includes much Sheng) or "other"."""
    words = _WORD.findall((text or "").lower())
    sw = sum(w in _SW for w in words)
    en = sum(w in _EN for w in words)
    if sw >= 2 and en >= 2:
        return "mixed"
    if sw >= 1 and sw > en:
        return "sw"
    if en >= 1:
        return "en"
    return "other"


@dataclass(frozen=True)
class CaseRow:
    """One case reduced to the fields an aggregate may use. ``owner`` is never emitted."""

    owner: UUID | str
    day: date
    verdicts: frozenset[str] = frozenset()
    outcomes: frozenset[str] = frozenset()
    topics: frozenset[str] = frozenset()
    languages: frozenset[str] = frozenset()
    claim_keys: frozenset[str] = frozenset()


@dataclass
class _Bucket:
    cases: int = 0
    owners: set = field(default_factory=set)

    def ok(self, k: int) -> bool:
        return self.cases >= k and len(self.owners) >= k


def _count(rows: list[CaseRow], pick) -> dict[str, _Bucket]:
    buckets: dict[str, _Bucket] = defaultdict(_Bucket)
    for row in rows:
        for key in pick(row):
            b = buckets[str(key)]
            b.cases += 1
            b.owners.add(row.owner)
    return buckets


def k_bucket(buckets: dict[str, _Bucket], k: int = K) -> dict[str, int]:
    """Keep buckets of at least k cases and k accounts; merge the rest into ``other``."""
    shown = {name: b for name, b in buckets.items() if b.ok(k)}
    other = _Bucket()
    for name, b in buckets.items():
        if name not in shown:
            other.cases += b.cases
            other.owners |= b.owners
    # Fold the smallest shown bucket in until "other" is itself large enough (or empty).
    while other.cases and not other.ok(k) and shown:
        name = min(shown, key=lambda n: (shown[n].cases, n))
        folded = shown.pop(name)
        other.cases += folded.cases
        other.owners |= folded.owners
    result = {name: b.cases for name, b in shown.items()}
    if other.cases and other.ok(k):
        result[OTHER] = other.cases
    return dict(sorted(result.items(), key=lambda kv: (kv[0] == OTHER, -kv[1], kv[0])))


def aggregate(rows: list[CaseRow], *, days: int, k: int = K) -> dict[str, object]:
    owners = {r.owner for r in rows}
    enough = len(rows) >= k and len(owners) >= k
    body: dict[str, object] = {
        "window_days": days,
        "k": k,
        "total_cases": len(rows) if enough else None,
    }
    if not enough:
        body.update(
            {
                "cases_per_day": {},
                "cases_per_verdict": {},
                "outcome_codes": {},
                "topics": {},
                "languages": {},
                "claims_in_circulation": [],
                "note": f"Fewer than {k} cases or accounts in this window, so nothing is shown.",
            }
        )
        return body
    body["cases_per_day"] = k_bucket(_count(rows, lambda r: [r.day.isoformat()]), k)
    body["cases_per_verdict"] = k_bucket(_count(rows, lambda r: r.verdicts or {"NO_RESULT"}), k)
    body["outcome_codes"] = k_bucket(_count(rows, lambda r: r.outcomes), k)
    body["topics"] = k_bucket(_count(rows, lambda r: r.topics), k)
    body["languages"] = k_bucket(_count(rows, lambda r: r.languages), k)

    circulating = []
    for key, bucket in _count(rows, lambda r: r.claim_keys).items():
        if bucket.ok(k) and key and not _PERSONAL.search(key):
            circulating.append({"claim": key[:MAX_KEY_CHARS], "cases": bucket.cases})
    circulating.sort(key=lambda item: (-item["cases"], item["claim"]))
    body["claims_in_circulation"] = circulating[:50]
    return body


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def load_rows(session: Session, days: int, now: datetime | None = None) -> list[CaseRow]:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    cases = list(
        session.execute(
            select(Investigation.id, Investigation.owner_id, Investigation.created_at)
            .where(Investigation.created_at >= since)
            .order_by(Investigation.created_at.desc())
            .limit(MAX_CASES)
        )
    )
    if not cases:
        return []
    ids = [c.id for c in cases]
    claims: dict[UUID, list[Claim]] = defaultdict(list)
    findings: dict[UUID, list[Finding]] = defaultdict(list)
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for claim in session.scalars(select(Claim).where(Claim.investigation_id.in_(chunk))):
            claims[claim.investigation_id].append(claim)
        for finding in session.scalars(select(Finding).where(Finding.investigation_id.in_(chunk))):
            findings[finding.investigation_id].append(finding)

    rows = []
    for case in cases:
        topics: set[str] = set()
        languages: set[str] = set()
        keys: set[str] = set()
        for claim in claims.get(case.id, []):
            if claim.claim_type:
                topics.add(f"claim_type:{claim.claim_type}")
            topic = detect_election_topic(claim.text)
            if topic.is_election:
                topics.add(f"election:{topic.kind}")
            languages.add(guess_language(claim.text))
            key = claim_key(claim.text)
            if key and not _PERSONAL.search(claim.text):
                keys.add(key)
        verdicts, outcomes = set(), set()
        for finding in findings.get(case.id, []):
            verdicts.add(finding.status)
            detail = (
                finding.confidence_detail if isinstance(finding.confidence_detail, dict) else {}
            )
            outcome = detail.get("outcome")
            if isinstance(outcome, dict) and outcome.get("code"):
                outcomes.add(str(outcome["code"]))
        rows.append(
            CaseRow(
                owner=case.owner_id,
                day=_as_utc(case.created_at).date(),
                verdicts=frozenset(verdicts),
                outcomes=frozenset(outcomes),
                topics=frozenset(topics),
                languages=frozenset(languages),
                claim_keys=frozenset(keys),
            )
        )
    return rows


def summary(
    session: Session, days: int = 30, *, now: datetime | None = None, k: int = K
) -> dict[str, object]:
    days = max(MIN_DAYS, min(MAX_DAYS, int(days)))
    return aggregate(load_rows(session, days, now), days=days, k=k)
