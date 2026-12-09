"""Every result gets a specific, honest reason, and agreement never lowers confidence."""

import pytest

from app.modules.conversations import messages as copy
from app.modules.investigations import outcome as o
from app.modules.investigations.evidence_ledger import owner_key
from app.modules.investigations.verdict_policy import EvidenceSignal, assess_verdict
from app.modules.sources.registry import authority_fits_claim
from app.modules.sources.tiers import source_tier_for_domain


def sig(domain, stance="SUPPORTS", claim="x", tier=None, group=None):
    return EvidenceSignal(
        evidence_id=domain,
        stance=stance,
        source_tier=tier or source_tier_for_domain(domain),
        independence_group_id=group or owner_key(domain) or domain,
        retrieved=True,
        authority_fits_claim=authority_fits_claim(domain, claim),
    )


def classify(verdict, signals, **kw):
    return o.classify_outcome(verdict=verdict, signals=signals, **kw)


# ---- the policy fix --------------------------------------------------------------------


def test_an_unregistered_site_that_merely_agrees_does_not_lower_confidence():
    claim = "Nairobi is the capital city of Kenya."
    official = [sig("nairobi.go.ke", claim=claim), sig("en.wikipedia.org", claim=claim)]
    with_extra = [*official, sig("kenyamissionun.org", claim=claim)]
    base = assess_verdict("SETTLED_FACT", "SUPPORTED", official, claim_text=claim)
    extra = assess_verdict("SETTLED_FACT", "SUPPORTED", with_extra, claim_text=claim)
    assert base.verdict == extra.verdict == "SUPPORTED"
    order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    assert order[extra.confidence] >= order[base.confidence]


def test_a_verdict_that_needs_the_unregistered_sites_is_still_held_back():
    claim = "A thing happened"
    only_unknown = [sig("a.example.com"), sig("b.example.net")]
    assert assess_verdict("CHECKABLE_EVENT", "SUPPORTED", only_unknown).verdict == (
        "INSUFFICIENT_EVIDENCE"
    )


# ---- decided results -------------------------------------------------------------------


def test_an_official_confirmation_says_so():
    result = classify("SUPPORTED", [sig("knbs.or.ke")], support_names=["KNBS"])
    assert result.code == o.CONFIRMED_OFFICIAL and "KNBS" in result.why


def test_several_outlets_without_an_official_source():
    signals = [sig("nation.africa"), sig("the-star.co.ke")]
    result = classify("SUPPORTED", signals, support_names=["Nation Africa", "The Star"])
    assert result.code == o.CONFIRMED_BY_SEVERAL


def test_refutation_by_an_official_source():
    result = classify("CONTRADICTED", [sig("esa.int", "CONTRADICTS")], challenge_names=["ESA"])
    assert result.code == o.REFUTED_OFFICIAL


def test_an_opinion_is_labelled_as_one():
    assert classify("NOT_VERIFIABLE", []).code == o.OPINION


# ---- undecided results: each cause is told apart -----------------------------------


def test_one_credible_outlet_is_reported_not_confirmed():
    result = classify(
        "INSUFFICIENT_EVIDENCE",
        [sig("nation.africa")],
        support_names=["Nation Africa"],
        retrieved_sources=1,
        support_domains=1,
    )
    assert result.code == o.SINGLE_CREDIBLE_REPORT
    assert "not yet confirmed" in result.headline and "Nation Africa" in result.why
    assert result.technical is False


def test_several_outlets_repeating_one_origin_are_counted_once():
    signals = [
        sig("nation.africa", group="origin-1"),
        sig("the-star.co.ke", group="origin-1"),
    ]
    result = classify(
        "INSUFFICIENT_EVIDENCE",
        signals,
        support_names=["Nation Africa", "The Star"],
        retrieved_sources=2,
        support_domains=2,
    )
    assert result.code == o.SAME_ORIGIN and "one origin" in result.headline


def test_credible_sources_that_disagree():
    signals = [sig("nation.africa"), sig("reuters.com", "CONTRADICTS")]
    result = classify(
        "INSUFFICIENT_EVIDENCE",
        signals,
        support_names=["Nation Africa"],
        challenge_names=["Reuters"],
        retrieved_sources=2,
    )
    assert result.code == o.CONFLICTING


def test_only_sources_we_cannot_vouch_for():
    signals = [sig("blog.example.com"), sig("news.example.net")]
    result = classify("INSUFFICIENT_EVIDENCE", signals, retrieved_sources=2)
    assert result.code == o.NO_RECOGNISED_SOURCES and "vouch" in result.headline


def test_pages_that_could_not_be_read_are_a_technical_problem_not_an_answer():
    result = classify("INSUFFICIENT_EVIDENCE", [], retrieved_sources=0, failed_sources=3)
    assert result.code == o.SOURCES_NOT_READ and result.technical is True


def test_nothing_found_does_not_imply_false():
    result = classify("INSUFFICIENT_EVIDENCE", [], retrieved_sources=0, failed_sources=0)
    assert result.code == o.NO_SOURCES_FOUND and "doesn't make it false" in result.why


def test_sources_read_but_none_addressed_the_claim():
    result = classify("INSUFFICIENT_EVIDENCE", [], retrieved_sources=3)
    assert result.code == o.NOT_ADDRESSED


@pytest.mark.parametrize(
    "verdict,signals,kw",
    [
        ("SUPPORTED", [sig("knbs.or.ke")], {}),
        ("CONTRADICTED", [sig("esa.int", "CONTRADICTS")], {}),
        ("PARTLY_TRUE", [], {}),
        ("NOT_VERIFIABLE", [], {}),
        ("INSUFFICIENT_EVIDENCE", [], {}),
        ("INSUFFICIENT_EVIDENCE", [sig("nation.africa")], {"support_domains": 1}),
    ],
)
def test_every_result_has_a_headline_a_reason_and_a_next_step(verdict, signals, kw):
    result = classify(verdict, signals, **kw)
    assert result.headline and result.why and result.next_step
    assert "insufficient" not in result.headline.lower()
    assert "inconclusive" not in result.headline.lower()


# ---- what a person sees on WhatsApp ----------------------------------------------------


def finding(status, outcome=None):
    detail = {"outcome": outcome.to_dict()} if outcome else None
    return copy.FindingView(
        status=status,
        claim="Nation Africa reported the new bundle",
        headline="generic explanation",
        confidence="LOW",
        confidence_reason="",
        confidence_detail=detail,
    )


def test_whatsapp_leads_with_the_specific_reason_for_an_undecided_result():
    outcome = classify(
        "INSUFFICIENT_EVIDENCE",
        [sig("nation.africa")],
        support_names=["Nation Africa"],
        retrieved_sources=1,
        support_domains=1,
    )
    text = copy.result_message(
        [finding("INSUFFICIENT_EVIDENCE", outcome)],
        source_names=["Nation Africa"],
        reference="AZ-1",
    )
    assert text.startswith("*Reported by one credible source, not yet confirmed*")
    assert "Not enough evidence yet" not in text
    assert "Nation Africa reported it" in text


def test_whatsapp_falls_back_to_the_old_wording_without_an_outcome():
    text = copy.result_message(
        [finding("INSUFFICIENT_EVIDENCE")], source_names=[], reference="AZ-1"
    )
    assert "Not enough evidence yet" in text


def test_a_decided_result_keeps_its_verdict_headline():
    outcome = classify("SUPPORTED", [sig("knbs.or.ke")], support_names=["KNBS"])
    text = copy.result_message(
        [finding("SUPPORTED", outcome)], source_names=["KNBS"], reference="AZ-1"
    )
    assert text.startswith("*Evidence supports this claim*")
