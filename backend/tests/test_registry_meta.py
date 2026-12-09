"""Registry provenance: lookup, validation and the shipped file."""

import json
from datetime import date

import pytest

from app.modules.sources import registry_meta as rm
from app.modules.sources.tiers import source_tier_for_domain

TODAY = date(2026, 12, 9)


def entry(**overrides):
    base = {
        "tier": "PRIMARY",
        "reason": "A statutory body.",
        "criterion": "OFFICIAL_BODY",
        "evidence_url": "https://example.go.ke/about",
        "reviewed_by": "panel",
        "reviewed_on": "2026-12-01",
        "review_due": "2027-06-01",
        "owner_group": None,
        "notes": None,
    }
    return {**base, **overrides}


def write(tmp_path, domains, raw=None):
    path = tmp_path / "meta.json"
    path.write_text(
        raw if raw is not None else json.dumps({"schema_version": 1, "domains": domains})
    )
    return path


def codes(path, **kw):
    kw.setdefault("tiers_path", path.with_name("none.json"))
    return {(p.domain, p.code) for p in rm.validate_registry(path, today=TODAY, **kw)}


def test_shipped_file_validates_and_is_non_empty():
    assert rm.META_PATH.exists()
    assert rm.validate_registry(today=TODAY) == []
    registry = rm.load_registry()
    assert len(registry) >= 10


def test_shipped_file_has_no_outlets_and_no_invented_review():
    for meta in rm.load_registry().values():
        assert meta.criterion in {"OFFICIAL_BODY", "IFCN_SIGNATORY"}
        assert meta.reviewed_by is None and meta.reviewed_on is None  # panel has not reviewed
        assert meta.evidence_url.startswith("https://")


def test_shipped_tiers_agree_with_source_tiers_json():
    for domain, meta in rm.load_registry().items():
        actual = source_tier_for_domain(domain)
        if actual != "UNKNOWN":  # mediacouncil.or.ke is not tiered yet
            assert actual == meta.tier, domain


def test_named_domains_present():
    registry = rm.load_registry()
    for domain in ("africacheck.org", "pesacheck.org", "mediacouncil.or.ke", "iebc.or.ke"):
        assert domain in registry


def test_lookup_exact_www_and_parent_never_substring():
    assert rm.lookup("www.iebc.or.ke").domain == "iebc.or.ke"
    assert rm.lookup("results.iebc.or.ke").domain == "iebc.or.ke"
    assert rm.lookup("https://www.pesacheck.org/some/page").domain == "pesacheck.org"
    assert rm.lookup("iebc.or.ke.evil.com") is None
    assert rm.lookup("notiebc.or.ke") is None
    assert rm.lookup("iebc-or-ke.com") is None
    assert rm.lookup("") is None and rm.lookup(None) is None


def test_longest_parent_wins():
    registry = {
        "go.ke": rm._entry("go.ke", entry()),
        "judiciary.go.ke": rm._entry("judiciary.go.ke", entry(reason="Courts.")),
    }
    assert rm.lookup("x.judiciary.go.ke", registry).domain == "judiciary.go.ke"
    assert rm.lookup("other.go.ke", registry).domain == "go.ke"


def test_reason_for_display():
    text = rm.reason_for_display("iebc.or.ke")
    assert "Independent Electoral" in text and "Provisional" in text
    assert rm.reason_for_display("unknown-site.example") is None
    reviewed = {"a.go.ke": rm._entry("a.go.ke", entry())}
    assert "Reviewed by panel on 2026-12-01" in rm.reason_for_display("a.go.ke", reviewed)


def test_missing_registry_file_is_empty(tmp_path):
    assert rm.load_registry(tmp_path / "absent.json") == {}
    assert rm.validate_registry(tmp_path / "absent.json") == []


def test_missing_reason_and_evidence_url(tmp_path):
    path = write(
        tmp_path,
        {
            "a.go.ke": entry(reason="", evidence_url=""),
            "b.go.ke": entry(evidence_url="javascript:x"),
        },
    )
    found = codes(path)
    assert ("a.go.ke", "MISSING_REASON") in found
    assert ("a.go.ke", "MISSING_EVIDENCE_URL") in found
    assert ("b.go.ke", "BAD_EVIDENCE_URL") in found


def test_review_overdue_and_missing_due(tmp_path):
    path = write(
        tmp_path,
        {
            "a.go.ke": entry(review_due="2026-12-08"),
            "b.go.ke": entry(review_due=None),
            "c.go.ke": entry(review_due="2026-12-09"),
        },
    )
    found = codes(path)
    assert ("a.go.ke", "REVIEW_OVERDUE") in found
    assert ("b.go.ke", "MISSING_REVIEW_DUE") in found
    assert not any(d == "c.go.ke" for d, _ in found)


def test_bad_tier_criterion_and_mismatch(tmp_path):
    path = write(
        tmp_path,
        {
            "a.go.ke": entry(tier="BOGUS"),
            "b.go.ke": entry(criterion="VIBES"),
            "c.go.ke": entry(criterion="IFCN_SIGNATORY"),
            "d.go.ke": entry(reviewed_on="2026-01-01", reviewed_by=None),
        },
    )
    found = codes(path)
    assert ("a.go.ke", "BAD_TIER") in found
    assert ("b.go.ke", "BAD_CRITERION") in found
    assert ("c.go.ke", "CRITERION_TIER_MISMATCH") in found
    assert ("d.go.ke", "BAD_REVIEW") in found


def test_duplicate_domain_key_is_reported(tmp_path):
    body = json.dumps(entry())
    raw = '{"domains": {"a.go.ke": ' + body + ', "a.go.ke": ' + body + "}}"
    assert ("a.go.ke", "LISTED_TWICE") in codes(write(tmp_path, None, raw))
    www = write(tmp_path, {"a.go.ke": entry(), "www.a.go.ke": entry()})
    assert ("a.go.ke", "LISTED_TWICE") in codes(www)


def test_domain_in_two_tiers_and_disagreement_with_tiers_json(tmp_path):
    tiers = tmp_path / "tiers.json"
    tiers.write_text(json.dumps({"PRIMARY": ["a.go.ke", "b.go.ke"], "FACT_CHECK": ["a.go.ke"]}))
    path = write(tmp_path, {"b.go.ke": entry(tier="FACT_CHECK", criterion="IFCN_SIGNATORY")})
    found = codes(path, tiers_path=tiers)
    assert ("a.go.ke", "TWO_TIERS") in found
    assert ("b.go.ke", "TIER_DISAGREES") in found


@pytest.mark.parametrize(
    "a, b",
    [
        ("nation.africa", "nation-africa.co"),  # hyphen and TLD swap
        ("iebc.or.ke", "iebc.co.ke"),  # TLD swap
        ("standardmedia.co.ke", "standardmedla.co.ke"),  # one character
        ("citizen.digital", "citizens.digital"),  # one character added
        ("kbc.co.ke", "k-bc.co.ke"),  # hyphen
    ],
)
def test_lookalikes_are_flagged(tmp_path, a, b):
    path = write(tmp_path, {a: entry(), b: entry()})
    assert any(code == "LOOKALIKE" for _, code in codes(path))


def test_unrelated_domains_and_same_owner_siblings_are_not_flagged(tmp_path):
    path = write(
        tmp_path,
        {
            "bbc.com": entry(owner_group="BBC"),
            "bbc.co.uk": entry(owner_group="BBC"),
            "africacheck.org": entry(),
            "pesacheck.org": entry(),
        },
    )
    assert not any(code == "LOOKALIKE" for _, code in codes(path))


def test_unreadable_file(tmp_path):
    path = write(tmp_path, None, "{not json")
    assert codes(path) == {("(file)", "UNREADABLE")}
