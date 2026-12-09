"""Election topic detection and the official-source rule."""

from dataclasses import dataclass
from datetime import date

import pytest

from app.modules.elections import (
    ALLEGATION_OF_FRAUD,
    CANDIDATES,
    DATES_AND_PROCESS,
    OTHER,
    REGISTRATION,
    RESULTS,
    apply_election_policy,
    detect_election_topic,
    election_policy,
)
from app.modules.elections import policy as policy_module


@dataclass
class Assessment:
    verdict: str
    confidence: str = "HIGH"
    confidence_reason: str = "two sources"
    rationale: str = "Sources agree."


@dataclass
class Signal:
    stance: str
    source_tier: str
    retrieved: bool = True
    authority_fits_claim: bool = False
    domain: str | None = None
    is_stale: bool | None = None
    published_date: str | None = None


@pytest.mark.parametrize(
    "text",
    [
        "IEBC has declared the winner of the presidential race",
        "Matokeo ya uchaguzi yametangazwa na IEBC",
        "Form 34A from Kibra shows a different count",
        "Fomu 34B imebadilishwa",
        "Tulienda kupiga kura asubuhi",
        "A Supreme Court petition was filed against the result",
        "Voter registration closes next week",
        "Usajili wa wapiga kura utaisha lini?",
        "The polling date for 2027 has moved",
        "Ballot papers were printed in Dubai",
        "Mtu alikamatwa na karatasi ya kura feki",
        "The election in Kenya will be held in 2027",
        "Tally centre results show 60% turnout in the county election",
    ],
)
def test_detects_election_topics(text):
    assert detect_election_topic(text).is_election


@pytest.mark.parametrize(
    "text",
    [
        "The club held an election for the new club captain",
        "Our football team voted for a captain",
        "Nimeshinda kura ya bahati nasibu ya Sportpesa",
        "The lottery draw results were announced; the kura winner got KES 2 million",
        "Timu ilipiga kura kumchagua nahodha",
        "KCSE results 2027 will be released in January",
        "The Pope was chosen at the conclave election",
        "Student council elections at the school",
        "",
        None,
        "Kenya Power has restored electricity in Nairobi",
        "The election is rigged",  # one weak word, no other context
    ],
)
def test_false_positives_are_not_election_topics(text):
    assert not detect_election_topic(text).is_election


def test_news_that_merely_mentions_iebc_is_not_strict():
    topic = detect_election_topic("The IEBC chairperson attended a funeral in Nyeri on Sunday")
    assert topic.is_election
    assert topic.kind == OTHER
    context = election_policy("The IEBC chairperson attended a funeral in Nyeri on Sunday")
    assert not context.official_required
    assert not topic.strict


def test_english_hint_ignores_bare_kura():
    assert not detect_election_topic("kura and results 2027", "en").is_election


@pytest.mark.parametrize(
    "text, kind",
    [
        ("IEBC declared 12 million votes for the winner", RESULTS),
        ("Matokeo ya uchaguzi wa rais yametangazwa", RESULTS),
        ("What is the voter registration deadline for the election?", REGISTRATION),
        ("When will the general election be held?", DATES_AND_PROCESS),
        ("Siku ya uchaguzi mkuu ni tarehe ngapi?", DATES_AND_PROCESS),
        ("The IEBC cleared a new presidential candidate to run", CANDIDATES),
        ("The IEBC servers were hacked and results changed", ALLEGATION_OF_FRAUD),
        ("Wizi wa kura ulifanyika, IEBC wameiba", ALLEGATION_OF_FRAUD),
    ],
)
def test_kinds(text, kind):
    assert detect_election_topic(text).kind == kind


def test_policy_lanes_and_caution_texts():
    ctx = election_policy("IEBC results tally shows the winner")
    assert ctx.official_required
    assert ctx.lane_domains[0] == "iebc.or.ke"
    assert set(ctx.lane_domains) == {
        "iebc.or.ke",
        "judiciary.go.ke",
        "kenyalaw.org",
        "parliament.go.ke",
        "mediacouncil.or.ke",
    }
    assert "only final when the IEBC declares" in ctx.caution_en
    assert (
        "unofficial tallies are not results" in ctx.caution_en.lower()
        or "not results" in ctx.caution_en
    )
    assert "IEBC" in ctx.caution_sw and "matokeo" in ctx.caution_sw.lower()
    assert "Independent Electoral" in ctx.publishing_bodies[0]


def test_court_claims_put_judiciary_first():
    ctx = election_policy("The Supreme Court petition on the election result was dismissed")
    assert ctx.lane_domains[0] == "judiciary.go.ke"
    assert any("Judiciary" in b for b in ctx.publishing_bodies)


def test_media_council_lane_cannot_decide():
    assert "mediacouncil.or.ke" not in policy_module.LANE_DOMAINS


def test_not_an_election_returns_inactive_context():
    ctx = election_policy("The club elected a captain")
    assert not ctx.is_election
    assert ctx.lanes == ()
    adjusted = apply_election_policy(Assessment("SUPPORTED"), ctx, [])
    assert not adjusted.changed and adjusted.verdict == "SUPPORTED"


CLAIM = "IEBC results: the tally shows candidate A won with 52% of the vote"


def test_results_claim_without_official_source_is_downgraded():
    ctx = election_policy(CLAIM)
    adjusted = apply_election_policy(
        Assessment("SUPPORTED"),
        ctx,
        [Signal("SUPPORTS", "REPUTABLE_REPORTING"), Signal("SUPPORTS", "REPUTABLE_REPORTING")],
    )
    assert adjusted.changed
    assert adjusted.verdict == "INSUFFICIENT_EVIDENCE"
    assert adjusted.confidence == "LOW"
    assert adjusted.original_verdict == "SUPPORTED"
    assert adjusted.outcome["code"] == policy_module.OFFICIAL_CONFIRMATION_NEEDED
    assert "Independent Electoral and Boundaries Commission" in adjusted.outcome["why"]
    assert "official confirmation" in adjusted.outcome["headline"].lower()


def test_contradicted_also_needs_official_source_on_the_same_side():
    ctx = election_policy(CLAIM)
    official_other_side = Signal("SUPPORTS", "PRIMARY", authority_fits_claim=True)
    adjusted = apply_election_policy(Assessment("CONTRADICTED"), ctx, [official_other_side])
    assert adjusted.verdict == "INSUFFICIENT_EVIDENCE"


def test_official_source_keeps_verdict():
    ctx = election_policy(CLAIM)
    adjusted = apply_election_policy(
        Assessment("SUPPORTED"),
        ctx,
        [Signal("SUPPORTS", "PRIMARY", authority_fits_claim=True, domain="iebc.or.ke")],
    )
    assert not adjusted.changed
    assert adjusted.verdict == "SUPPORTED"
    assert adjusted.caution_en


def test_primary_source_off_topic_does_not_count():
    ctx = election_policy(CLAIM)
    adjusted = apply_election_policy(
        Assessment("SUPPORTED"), ctx, [Signal("SUPPORTS", "PRIMARY", domain="health.go.ke")]
    )
    assert adjusted.verdict == "INSUFFICIENT_EVIDENCE"


def test_official_domain_counts_without_fit_flag():
    ctx = election_policy(CLAIM)
    adjusted = apply_election_policy(
        Assessment("SUPPORTED"), ctx, [Signal("SUPPORTS", "PRIMARY", domain="www.iebc.or.ke")]
    )
    assert not adjusted.changed


def test_unretrieved_official_source_does_not_count():
    ctx = election_policy(CLAIM)
    adjusted = apply_election_policy(
        Assessment("SUPPORTED"),
        ctx,
        [Signal("SUPPORTS", "PRIMARY", retrieved=False, domain="iebc.or.ke")],
    )
    assert adjusted.changed


def test_undecided_and_opinion_verdicts_are_left_alone():
    ctx = election_policy(CLAIM)
    for verdict in ("INSUFFICIENT_EVIDENCE", "NOT_VERIFIABLE"):
        adjusted = apply_election_policy(Assessment(verdict), ctx, [])
        assert not adjusted.changed and adjusted.verdict == verdict
        assert adjusted.caution_en


def test_other_kind_is_not_blocked():
    ctx = election_policy("The IEBC chairperson attended a funeral in Nyeri")
    adjusted = apply_election_policy(Assessment("SUPPORTED"), ctx, [Signal("SUPPORTS", "UNKNOWN")])
    assert not adjusted.changed


def test_stale_official_date_source_is_downgraded():
    ctx = election_policy("When is the voter registration deadline for the election?")
    assert ctx.kind == REGISTRATION and ctx.stale_after_days == 60
    old = Signal("SUPPORTS", "PRIMARY", domain="iebc.or.ke", published_date="2026-01-10")
    adjusted = apply_election_policy(Assessment("SUPPORTED"), ctx, [old], today=date(2026, 12, 1))
    assert adjusted.verdict == "INSUFFICIENT_EVIDENCE"
    assert adjusted.outcome["code"] == policy_module.OFFICIAL_SOURCE_STALE
    fresh = Signal("SUPPORTS", "PRIMARY", domain="iebc.or.ke", published_date="2026-11-20")
    kept = apply_election_policy(Assessment("SUPPORTED"), ctx, [fresh], today=date(2026, 12, 1))
    assert not kept.changed


def test_unknown_date_adds_a_note_not_a_downgrade():
    ctx = election_policy("When will the general election be held?")
    sig = Signal("SUPPORTS", "PRIMARY", domain="iebc.or.ke")
    adjusted = apply_election_policy(Assessment("SUPPORTED"), ctx, [sig], today=date(2026, 12, 1))
    assert not adjusted.changed
    assert adjusted.notes


def test_adjustment_does_not_mutate_input():
    a = Assessment("SUPPORTED")
    apply_election_policy(a, election_policy(CLAIM), [])
    assert a.verdict == "SUPPORTED"
