"""Evidence report PDF: layout robustness, numbered sources, safety."""

import io

from pypdf import PdfReader

from app.modules.reports.pdf import render_report_pdf

HOSTILE = '<script>alert("x")</script> & <img src=x onerror=alert(1)>'


def _source(i, stance="SUPPORTS", **extra):
    item = {
        "title": f"Utafiti wa kodi {i}",
        "publisher": f"KNBS {i}",
        "date": "2026-11-01",
        "url": f"https://www.knbs.or.ke/rent/{i}",
        "stance": stance,
        "passage": "Kodi ya nyumba imepanda kwa asilimia 5 jijini Nairobi. " * 3,
    }
    item.update(extra)
    return item


def _claim(text, sources, result="SUPPORTED"):
    return {
        "text": text,
        "result": result,
        "result_words": "Supported by the evidence found",
        "outcome": None,
        "why_undecided": None,
        "evidence_strength": {"label": "Strong evidence", "level": "HIGH"},
        "statement": "Rents rose.",
        "sources": sources,
        "limitations": [],
    }


def _report(claims):
    return {
        "reference": "AZ-TEST01",
        "date": "2026-12-01T09:00:00+00:00",
        "generated_at": "2026-12-09T14:32:00+00:00",
        "case_status": "COMPLETE",
        "summary": None,
        "claims": claims,
        "not_checked": ["Other places were not searched."],
        "limitations": ["The result may change."],
        "method": {"sources_discovered": 5, "sources_read": 4},
        "reviewer_decision": {"note": "To be completed by a person."},
        "evidence_not_proof": "This result is evidence, not proof.",
    }


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def test_structure_sections_and_page_numbers():
    pdf = render_report_pdf(_report([_claim("Kodi imepanda", [_source(1), _source(2)])]))
    reader = PdfReader(io.BytesIO(pdf))
    text = _text(pdf)
    for heading in ("Summary", "Claims and evidence", "Sources", "Method", "Reviewer decision"):
        assert heading in text
    assert "Evidence report" in text
    assert f"Page 1 of {len(reader.pages)}" in text
    assert "Prepared for the requester. Verify before publishing." in text
    assert "Needs more checking" in text and "Do not publish" in text


def test_sources_are_numbered_once_and_cited():
    shared = _source(1)
    claims = [
        _claim("Dai la kwanza", [shared, _source(2)]),
        _claim("Dai la pili", [dict(shared, stance="CONTRADICTS"), _source(3)]),
    ]
    text = _text(render_report_pdf(_report(claims)))
    assert "[1]" in text and "[2]" in text and "[3]" in text
    assert "[4]" not in text  # the shared source keeps one number


def test_empty_report_renders():
    pdf = render_report_pdf(_report([]))
    assert pdf.startswith(b"%PDF-")
    assert "No claims were recorded" in _text(pdf)


def test_many_claims_and_sources_paginate_without_error():
    claims = [
        _claim(f"Dai {n} " + "maneno marefu " * 60, [_source(n * 10 + i) for i in range(6)])
        for n in range(1, 8)
    ]
    pdf = render_report_pdf(_report(claims))
    assert len(PdfReader(io.BytesIO(pdf)).pages) > 5
    assert "+ 1 more claim" in _text(pdf)


def test_long_passage_is_cut_and_hostile_text_is_inert():
    claim = _claim(HOSTILE, [_source(1, passage=HOSTILE + " neno" * 500, title=HOSTILE)])
    claim["sources"].append(_source(2, url="javascript:alert(1)"))
    pdf = render_report_pdf(_report([claim]))
    text = _text(pdf)
    assert "neno neno" in text and "…" in text
    assert b"javascript:" not in pdf
    assert text.count("neno") < 300


def test_kiswahili_characters_render():
    claim = _claim("Serikali imepunguza bei ya unga kwa asilimia 30; ndiyo, ni kweli?", [])
    text = _text(render_report_pdf(_report([claim])))
    assert "Serikali imepunguza bei ya unga" in text
