"""Election claim policy: which sources to prefer and when only an official one may decide.

``election_policy(claim)`` is pure. ``apply_election_policy`` takes the verdict the pipeline
already reached (any object with ``verdict``, ``confidence``, ``confidence_reason`` and
``rationale``) and the evidence signals, and returns an adjusted copy plus a plain outcome.
It imports nothing from the investigation pipeline, so the lead can call it from the verdict
policy behind a flag. When the flag is off the pipeline never calls it and nothing changes.

The rule (Election Guidelines 2027, chapter 5.6: rely on official electoral body returns):
a claim about results, tallies, turnout, dates, registration or fraud in the count may only be
SUPPORTED or CONTRADICTED (or PARTLY_TRUE) when an official source, tier PRIMARY, that fits
the topic, addresses it on the same side. Otherwise the result becomes INSUFFICIENT_EVIDENCE
and says which body publishes the answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from app.modules.elections.topics import (
    ALLEGATION_OF_FRAUD,
    CANDIDATES,
    DATES_AND_PROCESS,
    OTHER,
    REGISTRATION,
    RESULTS,
    ElectionTopic,
    detect_election_topic,
)

OFFICIAL_CONFIRMATION_NEEDED = "ELECTION_OFFICIAL_CONFIRMATION_NEEDED"
OFFICIAL_SOURCE_STALE = "ELECTION_OFFICIAL_SOURCE_STALE"


@dataclass(frozen=True)
class OfficialLane:
    domain: str
    body: str
    role: str  # OFFICIAL_RESULTS, COURT, LAW, LEGISLATION, GUIDANCE
    publishes: str
    # Only a lane with decides=True can settle an election claim. Guidance explains how the
    # media should behave; it is not an electoral fact.
    decides: bool = True


IEBC = OfficialLane(
    "iebc.or.ke",
    "the Independent Electoral and Boundaries Commission (IEBC)",
    "OFFICIAL_RESULTS",
    "results, tallies, turnout, polling dates, voter registration, candidate lists",
)
JUDICIARY = OfficialLane(
    "judiciary.go.ke",
    "the Judiciary of Kenya",
    "COURT",
    "election petitions, rulings and court notices",
)
KENYA_LAW = OfficialLane(
    "kenyalaw.org",
    "Kenya Law",
    "LAW",
    "published judgments, election laws and legal notices",
)
PARLIAMENT = OfficialLane(
    "parliament.go.ke",
    "the Parliament of Kenya",
    "LEGISLATION",
    "election bills, Hansard and committee reports",
)
MEDIA_COUNCIL = OfficialLane(
    "mediacouncil.or.ke",
    "the Media Council of Kenya",
    "GUIDANCE",
    "the Guidelines for Election Coverage 2027 (how media should report, not results)",
    decides=False,
)
ALL_LANES = (IEBC, JUDICIARY, KENYA_LAW, PARLIAMENT, MEDIA_COUNCIL)
LANE_DOMAINS = frozenset(lane.domain for lane in ALL_LANES if lane.decides)

# Evidence older than this is flagged for kinds whose answers change with time.
STALE_AFTER_DAYS: dict[str, int] = {DATES_AND_PROCESS: 120, REGISTRATION: 60}

_CAUTION_EN = {
    RESULTS: (
        "Election results are only final when the IEBC declares them. Unofficial tallies, "
        "screenshots and counts shared on social media are not results."
    ),
    DATES_AND_PROCESS: (
        "Election dates and deadlines can change. Check the date on the IEBC's own notice "
        "before you rely on it or share it."
    ),
    REGISTRATION: (
        "Voter registration rules and deadlines change. Only the IEBC can confirm the current "
        "ones, so check its latest notice."
    ),
    ALLEGATION_OF_FRAUD: (
        "A claim that votes were rigged or results were changed is not proven by a screenshot "
        "or a post. Results are only final when the IEBC declares them, and disputes are "
        "decided by the courts."
    ),
    CANDIDATES: (
        "Who is cleared to run is decided by the IEBC. Check its published list, not a post "
        "or a message."
    ),
    OTHER: (
        "Results are only final when the IEBC declares them. Unofficial tallies are not results."
    ),
}
_CAUTION_SW = {
    RESULTS: (
        "Matokeo ya uchaguzi ni ya mwisho tu pale IEBC inapoyatangaza rasmi. Hesabu zisizo rasmi, "
        "picha za skrini na takwimu za mitandao ya kijamii si matokeo."
    ),
    DATES_AND_PROCESS: (
        "Tarehe na muda wa mwisho wa uchaguzi vinaweza kubadilika. Angalia tangazo la IEBC lenyewe "
        "na tarehe yake kabla ya kulitegemea au kulisambaza."
    ),
    REGISTRATION: (
        "Sheria na tarehe za mwisho za usajili wa wapiga kura hubadilika. IEBC pekee ndiyo "
        "inaweza kuthibitisha za sasa, kwa hivyo angalia tangazo lake la hivi karibuni."
    ),
    ALLEGATION_OF_FRAUD: (
        "Madai kwamba kura ziliibwa au matokeo yalibadilishwa hayathibitishwi na picha ya skrini "
        "au chapisho. Matokeo ni ya mwisho tu IEBC inapoyatangaza, na migogoro huamuliwa na "
        "mahakama."
    ),
    CANDIDATES: (
        "Anayeruhusiwa kugombea huamuliwa na IEBC. Angalia orodha yake rasmi, si chapisho "
        "au ujumbe."
    ),
    OTHER: ("Matokeo ni ya mwisho tu IEBC inapoyatangaza. Hesabu zisizo rasmi si matokeo."),
}


@dataclass(frozen=True)
class ElectionContext:
    topic: ElectionTopic
    kind: str  # RESULTS, DATES_AND_PROCESS, REGISTRATION, CANDIDATES, ALLEGATION_OF_FRAUD, OTHER
    lanes: tuple[OfficialLane, ...]
    official_required: bool
    publishing_bodies: tuple[str, ...]
    stale_after_days: int | None
    staleness_rule: str
    caution_en: str
    caution_sw: str
    rule: str

    @property
    def is_election(self) -> bool:
        return self.topic.is_election

    @property
    def lane_domains(self) -> tuple[str, ...]:
        return tuple(lane.domain for lane in self.lanes)


_INACTIVE = ElectionContext(
    topic=ElectionTopic(is_election=False),
    kind=OTHER,
    lanes=(),
    official_required=False,
    publishing_bodies=(),
    stale_after_days=None,
    staleness_rule="",
    caution_en="",
    caution_sw="",
    rule="",
)


def _ordered_lanes(topic: ElectionTopic) -> tuple[OfficialLane, ...]:
    first: list[OfficialLane]
    if topic.involves_court:
        first = [JUDICIARY, KENYA_LAW, IEBC]
    elif topic.involves_law:
        first = [PARLIAMENT, KENYA_LAW, IEBC]
    else:
        first = [IEBC]
    rest = [lane for lane in ALL_LANES if lane not in first]
    return tuple(first + rest)


def _bodies(topic: ElectionTopic, kind: str) -> tuple[str, ...]:
    bodies: list[str] = []
    if topic.involves_court:
        bodies += [JUDICIARY.body, KENYA_LAW.body]
        if kind in {RESULTS, ALLEGATION_OF_FRAUD}:
            bodies.append(IEBC.body)
    elif topic.involves_law:
        bodies += [PARLIAMENT.body, KENYA_LAW.body]
    else:
        bodies.append(IEBC.body)
        if kind == ALLEGATION_OF_FRAUD:
            bodies.append(JUDICIARY.body)
    return tuple(dict.fromkeys(bodies))


def election_policy(claim: str | None, language: str | None = None) -> ElectionContext:
    """The election handling for a claim, or an inactive context when it is not one."""
    topic = detect_election_topic(claim, language)
    if not topic.is_election:
        return _INACTIVE
    kind = topic.kind or OTHER
    required = topic.strict
    stale_days = STALE_AFTER_DAYS.get(kind)
    bodies = _bodies(topic, kind)
    if required:
        rule = (
            "This claim can only be marked supported or contradicted when an official source "
            f"({', '.join(bodies)}) addresses it. Otherwise official confirmation is needed."
        )
    else:
        rule = "Prefer official sources. No claim of this kind is blocked from a verdict."
    staleness = (
        f"Official evidence older than {stale_days} days is treated as possibly out of date."
        if stale_days
        else ""
    )
    return ElectionContext(
        topic=topic,
        kind=kind,
        lanes=_ordered_lanes(topic),
        official_required=required,
        publishing_bodies=bodies,
        stale_after_days=stale_days,
        staleness_rule=staleness,
        caution_en=_CAUTION_EN[kind],
        caution_sw=_CAUTION_SW[kind],
        rule=rule,
    )


# --- Applying the rule to a verdict ---------------------------------------------------


@dataclass(frozen=True)
class ElectionAdjustment:
    verdict: str
    confidence: str
    confidence_reason: str
    rationale: str
    changed: bool
    original_verdict: str
    outcome: dict[str, object] | None = None
    caution_en: str = ""
    caution_sw: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)


_DECIDED = {"SUPPORTED", "CONTRADICTED", "PARTLY_TRUE"}
_SIDE = {
    "SUPPORTED": {"SUPPORTS"},
    "CONTRADICTED": {"CONTRADICTS"},
    "PARTLY_TRUE": {"SUPPORTS", "CONTRADICTS"},
}


def _domain_ok(domain: str | None) -> bool:
    d = (domain or "").casefold().removeprefix("www.")
    return any(d == lane or d.endswith("." + lane) for lane in LANE_DOMAINS)


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        try:
            return date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            return None
    match = re.fullmatch(r"(\d{4})", text)
    if match:
        return date(int(match[1]), 12, 31)
    return None


def _is_official(signal: Any, sides: set[str]) -> bool:
    if getattr(signal, "stance", None) not in sides:
        return False
    if getattr(signal, "retrieved", True) is False:
        return False
    if getattr(signal, "source_tier", None) != "PRIMARY":
        return False
    # Must be about elections: either the registry says its remit fits, or it is one of the
    # election lanes. A health ministry page does not settle a tally.
    return bool(getattr(signal, "authority_fits_claim", False)) or _domain_ok(
        getattr(signal, "domain", None)
    )


def _is_stale(signal: Any, days: int, today: date) -> bool | None:
    flag = getattr(signal, "is_stale", None)
    if flag is True:
        return True
    when = _parse_date(getattr(signal, "published_date", None))
    if when is None:
        return flag  # None or False: nothing more is known
    return (today - when).days > days


def apply_election_policy(
    assessment: Any,
    context: ElectionContext,
    signals: Iterable[Any] = (),
    *,
    today: date | None = None,
) -> ElectionAdjustment:
    """Return the assessment adjusted for an election claim.

    ``assessment`` needs ``verdict``, ``confidence``, ``confidence_reason`` and ``rationale``.
    ``signals`` need ``stance`` and ``source_tier``; ``retrieved``, ``authority_fits_claim``,
    ``domain``, ``is_stale`` and ``published_date`` are used when present. Nothing is mutated.
    """
    verdict = str(getattr(assessment, "verdict", ""))
    confidence = str(getattr(assessment, "confidence", "LOW"))
    reason = str(getattr(assessment, "confidence_reason", ""))
    rationale = str(getattr(assessment, "rationale", ""))
    unchanged = ElectionAdjustment(
        verdict=verdict,
        confidence=confidence,
        confidence_reason=reason,
        rationale=rationale,
        changed=False,
        original_verdict=verdict,
    )
    if not context.is_election:
        return unchanged

    base = {
        **{"caution_en": context.caution_en, "caution_sw": context.caution_sw},
    }
    items: Sequence[Any] = list(signals)
    notes: list[str] = []
    if not context.official_required or verdict not in _DECIDED:
        return ElectionAdjustment(**{**unchanged.__dict__, **base})

    official = [s for s in items if _is_official(s, _SIDE[verdict])]
    bodies = " or ".join(context.publishing_bodies) or "the responsible official body"
    if not official:
        why = (
            "This is a claim about the election process or its results. Only an official "
            f"source can settle it, and none that addresses it was found. {bodies} "
            "publishes the answer."
        )
        outcome = {
            "code": OFFICIAL_CONFIRMATION_NEEDED,
            "headline": "Needs official confirmation",
            "why": why,
            "next_step": f"Check the notice or record published by {bodies}.",
            "technical": False,
        }
        return ElectionAdjustment(
            verdict="INSUFFICIENT_EVIDENCE",
            confidence="LOW",
            confidence_reason=(
                "Election claims need an official source, and none addressed this one."
            ),
            rationale=(rationale + " " if rationale else "")
            + "Election rule: no official source addresses this claim, so it is not marked "
            f"{verdict.lower().replace('_', ' ')}.",
            changed=True,
            original_verdict=verdict,
            outcome=outcome,
            notes=(f"was {verdict}",),
            **base,
        )

    if context.stale_after_days:
        today = today or datetime.now(UTC).date()
        states = [_is_stale(s, context.stale_after_days, today) for s in official]
        if all(state is True for state in states):
            why = (
                f"The official source is older than {context.stale_after_days} days. "
                f"{context.kind.replace('_', ' ').capitalize()} claims go out of date, "
                f"so the current answer needs a fresh notice from {bodies}."
            )
            outcome = {
                "code": OFFICIAL_SOURCE_STALE,
                "headline": "The official source may be out of date",
                "why": why,
                "next_step": f"Check the latest notice from {bodies}.",
                "technical": False,
            }
            return ElectionAdjustment(
                verdict="INSUFFICIENT_EVIDENCE",
                confidence="LOW",
                confidence_reason="The only official source found is old.",
                rationale=(rationale + " " if rationale else "")
                + "Election rule: dates and registration details go out of date.",
                changed=True,
                original_verdict=verdict,
                outcome=outcome,
                notes=(f"was {verdict}",),
                **base,
            )
        if any(state is None for state in states):
            notes.append("The date of the official source is unknown; check it is current.")
    return ElectionAdjustment(**{**unchanged.__dict__, **base, "notes": tuple(notes)})
