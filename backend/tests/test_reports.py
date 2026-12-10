"""Evidence report: content, escaping, owner isolation, undecided reasons."""

import io
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.case_graph import models as graph_models  # noqa: F401
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models
from app.modules.investigations.routes import web_owner_for
from app.modules.reports import build_report, render_report_html
from app.modules.reports.routes import router

PROXY = "proxy-secret-for-tests"
IDENTITY = "identity-key"
ALICE = "a" * 43
BOB = "b" * 43
HOSTILE = '<script>alert("x")</script> & <img src=x onerror=alert(1)>'
_n = iter(range(10**6))


def _settings():
    return SimpleNamespace(
        web_proxy_secret=SecretStr(PROXY),
        web_client_identity_key=SecretStr(IDENTITY),
        accounts_enabled=False,
        app_env="development",
        auth_mode="disabled",
    )


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = db
    with patch("app.modules.investigations.routes.get_settings", side_effect=_settings):
        yield SimpleNamespace(http=TestClient(app), factory=factory)


def headers(browser):
    return {"x-agent-zero-proxy": PROXY, "x-agent-zero-client": browser}


def owner_of(browser):
    return web_owner_for(browser, IDENTITY)


def make_case(
    session,
    owner,
    claim="Rent in Nairobi rose 5%",
    *,
    status="SUPPORTED",
    detail=None,
    passage="Rent rose by 5 percent.",
    validated=True,
    with_finding=True,
    case_status=InvestigationStatus.COMPLETE,
):
    if session.get(models.User, owner) is None:
        session.add(models.User(id=owner, external_subject=f"s-{owner}"))
    inv = models.Investigation(
        id=uuid4(),
        reference=f"AZ-T{next(_n):04d}",
        owner_id=owner,
        channel=Channel.WEB,
        input_type=InputType.TEXT,
        status=case_status,
        created_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
    session.add(inv)
    session.flush()
    claim_row = models.Claim(investigation_id=inv.id, text=claim, normalized_text=claim.lower())
    session.add(claim_row)
    session.flush()
    if with_finding:
        src = models.Source(
            investigation_id=inv.id,
            url="https://www.knbs.or.ke/rent",
            title="Rent survey",
            publisher="KNBS",
            domain="knbs.or.ke",
            published_at="2026-11-01",
            retrieval_status="RETRIEVED",
            retrieval_provider="trafilatura",
        )
        session.add(src)
        session.flush()
        ev = models.Evidence(
            investigation_id=inv.id,
            source_id=src.id,
            content=passage,
            method="TEXT",
            source_tier="PRIMARY",
            stance="SUPPORTS",
            excerpt_validated=validated,
        )
        session.add(ev)
        finding = models.Finding(
            investigation_id=inv.id,
            claim_id=claim_row.id,
            status=status,
            statement="Rents rose.",
            evidence_confidence="HIGH",
            confidence_detail=detail,
        )
        session.add(finding)
        session.flush()
        session.add(models.FindingEvidence(finding_id=finding.id, evidence_id=ev.id))
        session.add(models.SearchTrace(investigation_id=inv.id, provider="EXA"))
    session.commit()
    return inv


def test_report_content_and_blank_reviewer_block(world):
    with world.factory() as s:
        inv = make_case(
            s,
            owner_of(ALICE),
            detail={
                "score": 88,
                "outcome": {
                    "code": "CONFIRMED_OFFICIAL",
                    "headline": "Confirmed by an official or reference source",
                    "why": "KNBS directly support it.",
                    "next_step": "Open the sources.",
                    "technical": False,
                },
            },
        )
        report = build_report(s, owner_of(ALICE), inv.id)
    assert report["reference"] == inv.reference
    claim = report["claims"][0]
    assert claim["result"] == "SUPPORTED"
    assert claim["outcome"]["code"] == "CONFIRMED_OFFICIAL"
    assert claim["evidence_strength"]["label"].startswith("Strong evidence")
    src = claim["sources"][0]
    assert (src["title"], src["publisher"], src["date"], src["url"]) == (
        "Rent survey",
        "KNBS",
        "2026-11-01",
        "https://www.knbs.or.ke/rent",
    )
    assert src["passage"] == "Rent rose by 5 percent."
    assert report["method"]["search_providers"] == ["EXA"]
    assert report["method"]["readers"] == ["trafilatura"]
    block = report["reviewer_decision"]
    assert block["filled_in"] is False
    assert (
        block["reviewed_by"] is None and block["reviewed_on"] is None and block["decision"] is None
    )
    assert "evidence, not proof" in report["evidence_not_proof"]
    assert report["not_checked"]


def test_unvalidated_passage_is_not_quoted(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE), passage="invented text", validated=False)
        report = build_report(s, owner_of(ALICE), inv.id)
    src = report["claims"][0]["sources"][0]
    assert src["passage"] is None
    assert any("passage" in x for x in report["claims"][0]["limitations"])
    assert "invented text" not in render_report_html(report)


def test_hostile_text_is_escaped_in_html(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE), claim=HOSTILE, passage=HOSTILE)
        report = build_report(s, owner_of(ALICE), inv.id)
    report["claims"][0]["sources"][0]["url"] = "javascript:alert(1)"
    report["claims"][0]["sources"][0]["title"] = HOSTILE
    page = render_report_html(report)
    assert "<script" not in page.lower()
    assert "<img" not in page.lower()
    assert "&lt;script&gt;" in page
    assert 'href="javascript' not in page
    assert "&lt;img" in page


def test_html_is_self_contained(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
        page = render_report_html(build_report(s, owner_of(ALICE), inv.id))
    lowered = page.lower()
    for forbidden in ("<script", "<link", "<img", "@import", "url(", "<iframe"):
        assert forbidden not in lowered
    assert "Reviewer decision" in page
    assert "@media print" in page
    assert page.startswith("<!DOCTYPE html>")


def test_report_without_findings(world):
    with world.factory() as s:
        inv = make_case(
            s, owner_of(ALICE), with_finding=False, case_status=InvestigationStatus.PROCESSING
        )
        report = build_report(s, owner_of(ALICE), inv.id)
    assert report["claims"][0]["result"] == "NOT_CHECKED"
    assert report["claims"][0]["sources"] == []
    assert "no findings" in report["summary"].lower()
    assert render_report_html(report)


def test_undecided_result_shows_the_specific_reason(world):
    outcome = {
        "code": "SINGLE_CREDIBLE_REPORT",
        "headline": "Reported by one credible source, not yet confirmed",
        "why": "The Standard reported it. I didn't find a second independent source.",
        "next_step": "Treat it as reported, not confirmed.",
        "technical": False,
    }
    with world.factory() as s:
        inv = make_case(
            s, owner_of(ALICE), status="INSUFFICIENT_EVIDENCE", detail={"outcome": outcome}
        )
        report = build_report(s, owner_of(ALICE), inv.id)
    claim = report["claims"][0]
    assert claim["why_undecided"]["why"] == outcome["why"]
    assert claim["evidence_strength"]["level"] is None
    page = render_report_html(report)
    assert "didn&#x27;t find a second independent source" in page
    assert "Reported by one credible source" in page


def test_undecided_old_case_without_outcome_says_so(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE), status="INSUFFICIENT_EVIDENCE", detail=None)
        report = build_report(s, owner_of(ALICE), inv.id)
    assert "No specific reason was recorded" in report["claims"][0]["why_undecided"]["why"]


def test_election_claim_carries_caution(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE), claim="IEBC tally shows candidate A won 52% of votes")
        report = build_report(s, owner_of(ALICE), inv.id)
    assert report["is_election_related"] is True
    assert any("IEBC declares" in x for x in report["claims"][0]["limitations"])


def test_route_json_and_html_for_owner(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
    r = world.http.get(f"/api/v1/investigations/{inv.id}/report", headers=headers(ALICE))
    assert r.status_code == 200
    assert r.json()["reference"] == inv.reference
    assert r.headers["cache-control"] == "no-store"
    h = world.http.get(
        f"/api/v1/investigations/{inv.id}/report?format=html", headers=headers(ALICE)
    )
    assert h.status_code == 200
    assert h.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in h.headers["content-security-policy"]
    assert inv.reference in h.text


def test_route_other_owner_gets_404_and_nothing_leaks(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
    for fmt in ("json", "html", "pdf"):
        r = world.http.get(
            f"/api/v1/investigations/{inv.id}/report?format={fmt}", headers=headers(BOB)
        )
        assert r.status_code == 404
        assert inv.reference not in r.text
    missing = world.http.get(f"/api/v1/investigations/{uuid4()}/report", headers=headers(ALICE))
    assert missing.status_code == 404


def test_route_requires_web_proxy_and_valid_format(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
    assert world.http.get(f"/api/v1/investigations/{inv.id}/report").status_code == 401
    bad = world.http.get(
        f"/api/v1/investigations/{inv.id}/report?format=docx", headers=headers(ALICE)
    )
    assert bad.status_code == 422


def test_route_pdf_for_owner_is_a_branded_download(world):
    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
    r = world.http.get(
        f"/api/v1/investigations/{inv.id}/report?format=pdf", headers=headers(ALICE)
    )
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-")
    assert f'filename="agent-zero-{inv.reference}.pdf"' in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"


def test_pdf_escapes_hostile_text_and_links_only_web_urls(world):
    from pypdf import PdfReader

    from app.modules.reports.pdf import render_report_pdf

    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE), claim=HOSTILE, passage=HOSTILE)
        report = build_report(s, owner_of(ALICE), inv.id)
    report["claims"][0]["sources"][0]["url"] = "javascript:alert(1)"
    pdf = render_report_pdf(report)
    reader = PdfReader(io.BytesIO(pdf))
    text = "".join(page.extract_text() for page in reader.pages)
    assert inv.reference in text and "You decide".upper() in text.upper()
    assert "AI investigates. Humans decide." in text
    assert b"javascript:" not in pdf
    assert reader.metadata.title.startswith("Agent Zero evidence report")


def test_pdf_names_no_model_vendor(world):
    from app.modules.reports.pdf import render_report_pdf

    with world.factory() as s:
        inv = make_case(s, owner_of(ALICE))
        report = build_report(s, owner_of(ALICE), inv.id)
    report["method"]["models"] = ["gpt-5-mini"]
    report["method"]["search_providers"] = ["openai_web_search"]
    from pypdf import PdfReader

    text = "".join(
        p.extract_text() for p in PdfReader(io.BytesIO(render_report_pdf(report))).pages
    ).lower()
    assert "gpt" not in text and "openai" not in text


def test_case_results_api_names_no_tool_or_model_vendor():
    from app.modules.investigations.routes import public_tool_name

    for internal in ("openai_web_search", "exa", "jina_reader", "exa_contents", "gdelt"):
        public = public_tool_name(internal)
        assert "openai" not in public and "exa" not in public and "jina" not in public
    assert public_tool_name("some_new_vendor") == "search"
    assert public_tool_name(None) is None


def test_discovery_methods_name_no_vendor():
    from app.modules.investigations.routes import public_discovery_method

    assert public_discovery_method("OPENAI_WEB_SEARCH") == "WEB_SEARCH"
    assert public_discovery_method("EXA") == "SEARCH_INDEX"
    assert public_discovery_method("SUBMITTED_URL") == "SUBMITTED_URL"
    assert public_discovery_method("MODEL_PROPOSED") == "MODEL_PROPOSED"
