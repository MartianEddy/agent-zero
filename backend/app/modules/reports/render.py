# ruff: noqa: E501
"""Render a report dict as one self-contained, print-friendly HTML page.

No scripts, no external assets, no remote fonts. Every dynamic value goes through
``html.escape``. Links are only made for http and https URLs. Use the browser's Print, then
Save as PDF.
"""

from __future__ import annotations

from html import escape
from typing import Any

CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)

_CSS = """
body{font:15px/1.5 Georgia,'Times New Roman',serif;color:#111;max-width:780px;margin:24px auto;padding:0 16px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:26px 0 8px;border-bottom:1px solid #999;padding-bottom:3px}
h3{font-size:15px;margin:14px 0 4px}
.meta{color:#444;font-size:13px}.claim{border:1px solid #bbb;border-radius:4px;padding:10px 14px;margin:12px 0;break-inside:avoid}
.result{font-weight:bold}blockquote{margin:6px 0 6px 12px;padding-left:10px;border-left:3px solid #999;white-space:pre-wrap;overflow-wrap:anywhere}
.src{margin:10px 0;overflow-wrap:anywhere}.box{border:2px solid #111;padding:10px 14px;margin:18px 0;break-inside:avoid}
.line{display:block;border-bottom:1px solid #111;height:22px;margin:6px 0}.note{font-style:italic}
ul{margin:4px 0 4px 20px;padding:0}
@media print{body{margin:0;max-width:none}a{color:#000;text-decoration:none}}
""".strip()


def _t(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def _link(url: object) -> str:
    text = str(url or "")
    if text.lower().startswith(("http://", "https://")):
        return f'<a href="{_t(text)}" rel="noopener noreferrer">{_t(text)}</a>'
    return _t(text) or "not recorded"


def _list(items: list[Any]) -> str:
    if not items:
        return "<p>None recorded.</p>"
    return "<ul>" + "".join(f"<li>{_t(item)}</li>" for item in items) + "</ul>"


def _source(item: dict[str, Any]) -> str:
    passage = item.get("passage")
    quote = (
        f"<blockquote>{_t(passage)}</blockquote>"
        if passage
        else '<p class="note">No passage is quoted: it could not be checked against the page.</p>'
    )
    return (
        '<div class="src">'
        f"<strong>{_t(item.get('title') or 'Untitled page')}</strong><br>"
        f"Publisher: {_t(item.get('publisher') or 'not recorded')} | "
        f"Date: {_t(item.get('date') or 'not recorded')} | "
        f"Position on the claim: {_t(item.get('stance'))}<br>"
        f"URL: {_link(item.get('url'))}"
        f"{quote}</div>"
    )


def _claim(index: int, claim: dict[str, Any]) -> str:
    parts = [
        '<div class="claim">',
        f"<h3>Claim {index}</h3>",
        f"<p>{_t(claim.get('text'))}</p>",
        f'<p class="result">Result: {_t(claim.get("result_words"))}</p>',
    ]
    outcome = claim.get("outcome")
    if isinstance(outcome, dict) and outcome.get("headline"):
        parts.append(
            f"<p><strong>{_t(outcome.get('headline'))}.</strong> {_t(outcome.get('why'))} "
            f"Next step: {_t(outcome.get('next_step'))}</p>"
        )
    why = claim.get("why_undecided")
    if isinstance(why, dict) and not outcome:
        parts.append(f"<p>Reason it is undecided: {_t(why.get('why'))}</p>")
    strength = claim.get("evidence_strength") or {}
    parts.append(f"<p>Evidence strength: {_t(strength.get('label'))}</p>")
    if claim.get("statement"):
        parts.append(f"<p>Finding as drafted by the system: {_t(claim.get('statement'))}</p>")
    sources = claim.get("sources") or []
    parts.append("<h3>Sources</h3>")
    parts.append("".join(_source(s) for s in sources) if sources else "<p>No sources listed.</p>")
    if claim.get("limitations"):
        parts.append("<h3>Limits for this claim</h3>" + _list(list(claim["limitations"])))
    parts.append("</div>")
    return "".join(parts)


def render_report_html(report: dict[str, Any]) -> str:
    """A complete HTML document for the report."""
    method = report.get("method") or {}
    reviewer = report.get("reviewer_decision") or {}
    claims = report.get("claims") or []
    body = [
        f"<h1>Evidence report {_t(report.get('reference'))}</h1>",
        f'<p class="meta">Case date: {_t(report.get("date"))} | '
        f"Report generated: {_t(report.get('generated_at'))} | "
        f"Case status: {_t(report.get('case_status'))}</p>",
        f'<div class="box"><strong>{_t(report.get("evidence_not_proof"))}</strong></div>',
    ]
    if report.get("summary"):
        body.append(f"<p>{_t(report['summary'])}</p>")
    body.append("<h2>Claims and results</h2>")
    body.append("".join(_claim(i, c) for i, c in enumerate(claims, 1)) or "<p>No claims.</p>")
    body.append("<h2>What was not checked</h2>" + _list(list(report.get("not_checked") or [])))
    body.append("<h2>Limitations</h2>" + _list(list(report.get("limitations") or [])))
    body.append(
        "<h2>How the case was run</h2><ul>"
        f"<li>Search providers: {_t(', '.join(method.get('search_providers') or []) or 'none recorded')}</li>"
        f"<li>Page readers: {_t(', '.join(method.get('readers') or []) or 'none recorded')}</li>"
        f"<li>Models: {_t(', '.join(method.get('models') or []) or 'none recorded')}</li>"
        f"<li>Sources found: {_t(method.get('sources_discovered'))}; read: {_t(method.get('sources_read'))}</li>"
        f'</ul><p class="meta">{_t(method.get("note"))}</p>'
    )
    body.append(
        '<div class="box"><h2 style="border:0;margin-top:0">Reviewer decision</h2>'
        f'<p class="note">{_t(reviewer.get("note"))}</p>'
        '<p>Reviewed by (name and role):</p><span class="line"></span>'
        '<p>Date:</p><span class="line"></span>'
        '<p>Decision:</p><span class="line"></span></div>'
    )
    body.append(f'<p class="meta">{_t(report.get("evidence_not_proof"))}</p>')
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{_t(CONTENT_SECURITY_POLICY)}">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Evidence report {_t(report.get('reference'))}</title>"
        f"<style>{_CSS}</style></head><body>{''.join(body)}</body></html>"
    )
