"""Render a report dict as a formal Agent Zero verification dossier (PDF).

Pure Python (ReportLab), so the server needs no browser or system libraries. The Geist fonts
(SIL Open Font License, see assets/GEIST-OFL.txt) are bundled, so Kiswahili and other
Latin-script text renders the same everywhere. Every value from the case is escaped before it
reaches ReportLab's markup, and only http and https URLs become links.

Layout: a cover page (brand band, case facts, verdict per claim, the "evidence, not proof"
note), then numbered sections: 1 Summary, 2 Claims and evidence, 3 Sources, 4 What was not
checked, 5 Limitations, 6 Method, 7 Reviewer decision. Passages cite the numbered sources
with [1], [2]. Colour is only ever a second signal: every result also has a word and a shape.
"""

from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    HRFlowable,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ASSETS = Path(__file__).parent / "assets"

# Brand colours, from frontend/src/app/globals.css.
NIGHT = colors.HexColor("#070c09")
INK = colors.HexColor("#151915")
MUTED = colors.HexColor("#5b6358")
LINE = colors.HexColor("#d9dcd2")
HAIR = colors.HexColor("#e8eae3")
SUBTLE = colors.HexColor("#f4f5f0")
BRAND = colors.HexColor("#a3ff47")
BRAND_INK = colors.HexColor("#2d5a0f")

PAGE_W, PAGE_H = A4
MARGIN = 20 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
COVER_BAND_H = 88 * mm
RUN_HEADER_H = 13 * mm
FOOTER_RULE_Y = 17 * mm
BOTTOM_MARGIN = 24 * mm

NOT_PROOF = (
    "This result is evidence, not proof. It describes what the sources found at the time of "
    "the check, and a person must decide what to do with it."
)

# Result -> (short word, colour). Colour is never the only signal: each has a shape and a word.
RESULTS = {
    "SUPPORTED": ("Supported", "#17603a"),
    "CONTRADICTED": ("Contradicted", "#922e27"),
    "PARTLY_TRUE": ("Partly true", "#9a6a0c"),
    "MISLEADING": ("Misleading", "#9a6a0c"),
    "INSUFFICIENT_EVIDENCE": ("Undecided", "#3f4585"),
    "NOT_VERIFIABLE": ("Not checkable", "#3f4585"),
    "NOT_CHECKED": ("Not assessed", "#4a505a"),
}
DEFAULT_RESULT = ("No result", "#4a505a")
STANCE_WORDS = {
    "SUPPORTS": "Supports the claim",
    "CONTRADICTS": "Challenges the claim",
    "CONTEXT": "Adds context",
    "UNCLEAR": "Unclear",
}
STANCE_SHORT = {
    "SUPPORTS": "Supports",
    "CONTRADICTS": "Challenges",
    "CONTEXT": "Context",
    "UNCLEAR": "Unclear",
}
STRENGTH_SHORT = {"HIGH": "Strong", "MEDIUM": "Moderate", "LOW": "Weak"}

PASSAGE_MAX = 700
CLAIM_MAX = 600
FIELD_MAX = 900
COVER_CLAIMS = 6

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@lru_cache(maxsize=1)
def _fonts() -> dict[str, str]:
    """Register the bundled fonts once. Falls back to Helvetica if a file is missing."""
    try:
        for name, file in (
            ("Geist", "Geist-Regular.ttf"),
            ("Geist-Medium", "Geist-Medium.ttf"),
            ("Geist-SemiBold", "Geist-SemiBold.ttf"),
            ("Geist-Bold", "Geist-Bold.ttf"),
            ("Geist-Italic", "Geist-Italic.ttf"),
            ("GeistMono", "GeistMono-Medium.ttf"),
        ):
            pdfmetrics.registerFont(TTFont(name, str(ASSETS / file)))
        pdfmetrics.registerFontFamily(
            "Geist", normal="Geist", bold="Geist-Bold", italic="Geist-Italic",
            boldItalic="Geist-Bold",
        )
        return {
            "regular": "Geist", "medium": "Geist-Medium", "semi": "Geist-SemiBold",
            "bold": "Geist-Bold", "italic": "Geist-Italic", "mono": "GeistMono",
        }
    except Exception:  # pragma: no cover - only when the assets are missing
        return {
            "regular": "Helvetica", "medium": "Helvetica", "semi": "Helvetica-Bold",
            "bold": "Helvetica-Bold", "italic": "Helvetica-Oblique", "mono": "Courier",
        }


def _styles() -> dict[str, ParagraphStyle]:
    f = _fonts()
    body = ParagraphStyle("body", fontName=f["regular"], fontSize=9.5, leading=14, textColor=INK)
    return {
        "body": body,
        "lead": ParagraphStyle("lead", parent=body, fontSize=10.5, leading=16),
        "muted": ParagraphStyle("muted", parent=body, textColor=MUTED, fontSize=8.5, leading=12),
        "keepnote": ParagraphStyle(
            "keepnote", parent=body, textColor=MUTED, fontSize=8.5, leading=12, keepWithNext=1
        ),
        "small": ParagraphStyle("small", parent=body, textColor=MUTED, fontSize=7.5, leading=10),
        "eyebrow": ParagraphStyle(
            "eyebrow", parent=body, fontName=f["semi"], fontSize=7.5, leading=10,
            textColor=BRAND_INK, spaceAfter=3,
        ),
        "claim": ParagraphStyle(
            "claim", parent=body, fontName=f["semi"], fontSize=11.5, leading=16
        ),
        "headline": ParagraphStyle("headline", parent=body, fontName=f["bold"], leading=14),
        "label": ParagraphStyle(
            "label", parent=body, fontName=f["semi"], fontSize=7.5, leading=10, textColor=MUTED
        ),
        "sub": ParagraphStyle(
            "sub", parent=body, fontName=f["semi"], fontSize=8, leading=10, textColor=INK,
            spaceBefore=10, spaceAfter=4, keepWithNext=1,
        ),
        "quote": ParagraphStyle(
            "quote", parent=body, fontName=f["italic"], fontSize=9, leading=13.5
        ),
        "bullet": ParagraphStyle(
            "bullet", parent=body, leftIndent=11, bulletIndent=1, spaceAfter=3
        ),
        "th": ParagraphStyle(
            "th", parent=body, fontName=f["semi"], fontSize=7.5, leading=10,
            textColor=colors.white,
        ),
        "cell": ParagraphStyle("cell", parent=body, fontSize=8.5, leading=12),
        "ref": ParagraphStyle(
            "ref", parent=body, fontName=f["mono"], fontSize=8, leading=11, textColor=INK
        ),
    }


# ---------------------------------------------------------------------------- text helpers


def _clean(value: object) -> str:
    return _CONTROL.sub("", "" if value is None else str(value))


def _t(value: object) -> str:
    return escape(_clean(value))


def _cut(value: object, limit: int) -> str:
    """Trim to ``limit`` characters at a word boundary, marking the cut."""
    text = " ".join(_clean(value).split())
    if len(text) <= limit:
        return text
    head = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.-")
    return (head or text[:limit]) + " …"


def _p(markup: str, style: ParagraphStyle) -> Paragraph:
    """A paragraph that cannot crash the report: unparseable markup falls back to plain text."""
    try:
        return Paragraph(markup, style)
    except Exception:  # pragma: no cover - defensive
        plain = escape(re.sub(r"<[^>]*>", "", markup))
        return Paragraph(plain, style)


def _is_web(url: object) -> bool:
    return str(url or "").strip().lower().startswith(("http://", "https://"))


def _link(url: object, label: str | None = None) -> str:
    text = _clean(url).strip()
    shown = escape(label) if label is not None else escape(text)
    if _is_web(text):
        return f'<link href="{escape(text, {chr(34): "&quot;"})}" color="#2d5a0f">{shown}</link>'
    return shown or "not recorded"


def _short_url(url: str, limit: int = 44) -> str:
    parsed = urlparse(url)
    host = (parsed.netloc or "").removeprefix("www.")
    path = parsed.path.rstrip("/")
    text = host + (path if path else "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _when(value: object, *, time: bool = True) -> str:
    if not value:
        return "not recorded"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.strftime("%d %B %Y, %H:%M UTC" if time else "%d %B %Y")
    except ValueError:
        return _clean(value)


def _result(claim: dict[str, Any]) -> tuple[str, str]:
    return RESULTS.get(str(claim.get("result") or ""), DEFAULT_RESULT)


def _status_words(report: dict[str, Any]) -> str:
    raw = str(report.get("case_status") or "").replace("_", " ").strip().lower()
    return raw.capitalize() if raw else "Not recorded"


# ---------------------------------------------------------------------------- flowables


class SectionHead(Flowable):
    """A numbered section heading: hairline, short lime marker, number and title."""

    keepWithNext = 1

    def __init__(self, number: int, title: str) -> None:
        super().__init__()
        self.number, self.title = number, title
        self.spaceBefore = 9 * mm
        self.spaceAfter = 2 * mm
        self.height_ = 12 * mm

    def wrap(self, availWidth, availHeight):
        self.width_ = availWidth
        return availWidth, self.height_

    def draw(self) -> None:
        f, c, h = _fonts(), self.canv, self.height_
        key = f"section-{self.number}"
        c.bookmarkPage(key)
        c.addOutlineEntry(f"{self.number}. {self.title}", key, 0, 0)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(0, h, self.width_, h)
        c.setFillColor(BRAND)
        c.rect(0, h - 1.1, 16 * mm, 2.2, stroke=0, fill=1)
        c.setFillColor(BRAND_INK)
        c.setFont(f["mono"], 10)
        c.drawString(0, h - 17, f"{self.number}.")
        c.setFillColor(INK)
        c.setFont(f["bold"], 15)
        c.drawString(9 * mm, h - 18, self.title)


class VerdictIcon(Flowable):
    """A result glyph drawn from shapes, so the result never relies on colour alone."""

    def __init__(self, result: str, size: float = 9 * mm) -> None:
        super().__init__()
        self.result, self.size = result, size
        self.color = colors.HexColor(RESULTS.get(result, DEFAULT_RESULT)[1])

    def wrap(self, availWidth, availHeight):
        return self.size, self.size

    def draw(self) -> None:
        c, s, f = self.canv, self.size, _fonts()
        mid, r = s / 2, s / 2 - 0.6
        c.setStrokeColor(self.color)
        c.setFillColor(self.color)
        c.setLineCap(1)
        c.setLineJoin(1)
        if self.result == "SUPPORTED":
            c.circle(mid, mid, r, stroke=0, fill=1)
            c.setStrokeColor(colors.white)
            c.setLineWidth(s * 0.11)
            p = c.beginPath()
            p.moveTo(s * 0.27, s * 0.5)
            p.lineTo(s * 0.43, s * 0.34)
            p.lineTo(s * 0.74, s * 0.68)
            c.drawPath(p, stroke=1, fill=0)
        elif self.result == "CONTRADICTED":
            c.circle(mid, mid, r, stroke=0, fill=1)
            c.setStrokeColor(colors.white)
            c.setLineWidth(s * 0.11)
            c.line(s * 0.33, s * 0.33, s * 0.67, s * 0.67)
            c.line(s * 0.33, s * 0.67, s * 0.67, s * 0.33)
        elif self.result in {"PARTLY_TRUE", "MISLEADING"}:
            c.wedge(mid - r, mid - r, mid + r, mid + r, 90, 180, stroke=0, fill=1)
            c.setLineWidth(1.3)
            c.circle(mid, mid, r, stroke=1, fill=0)
        elif self.result == "INSUFFICIENT_EVIDENCE":
            c.setLineWidth(1.5)
            c.circle(mid, mid, r, stroke=1, fill=0)
            c.setFont(f["bold"], s * 0.62)
            c.drawCentredString(mid, mid - s * 0.22, "?")
        elif self.result == "NOT_VERIFIABLE":
            c.setLineWidth(1.5)
            p = c.beginPath()
            p.moveTo(mid, mid + r)
            p.lineTo(mid + r, mid)
            p.lineTo(mid, mid - r)
            p.lineTo(mid - r, mid)
            p.close()
            c.drawPath(p, stroke=1, fill=0)
            c.setLineWidth(1.5)
            c.line(s * 0.34, mid, s * 0.66, mid)
        else:
            c.setLineWidth(1.3)
            c.setDash(2, 2)
            c.circle(mid, mid, r, stroke=1, fill=0)
            c.setDash()


class CheckBox(Flowable):
    """An empty tick box for the reviewer to mark by hand."""

    def __init__(self, size: float = 4.6 * mm) -> None:
        super().__init__()
        self.size = size

    def wrap(self, availWidth, availHeight):
        return self.size, self.size

    def draw(self) -> None:
        self.canv.setStrokeColor(INK)
        self.canv.setLineWidth(0.9)
        self.canv.rect(0.5, 0.5, self.size - 1, self.size - 1, stroke=1, fill=0)


# ---------------------------------------------------------------------------- sources


def _collect_sources(
    claims: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[list[tuple[int, dict[str, Any]]]]]:
    """Number each distinct source once, in order of first citation, across all claims."""
    registry: list[dict[str, Any]] = []
    index: dict[object, int] = {}
    per_claim: list[list[tuple[int, dict[str, Any]]]] = []
    for claim in claims:
        refs: list[tuple[int, dict[str, Any]]] = []
        for item in claim.get("sources") or []:
            if not isinstance(item, dict):
                continue
            url = _clean(item.get("url")).strip()
            descriptor = (
                _clean(item.get("publisher")).lower(),
                _clean(item.get("title")).lower(),
                _clean(item.get("date")).lower(),
            )
            key: object = url.lower() if _is_web(url) else descriptor
            if key == ("", "", ""):
                key = ("anonymous", len(registry))
            if key not in index:
                registry.append(
                    {
                        "n": len(registry) + 1,
                        "publisher": item.get("publisher"),
                        "title": item.get("title"),
                        "date": item.get("date"),
                        "url": url if _is_web(url) else "",
                        "stances": [],
                    }
                )
                index[key] = len(registry)
            entry = registry[index[key] - 1]
            stance = str(item.get("stance") or "UNCLEAR")
            if stance not in entry["stances"]:
                entry["stances"].append(stance)
            refs.append((entry["n"], item))
        per_claim.append(refs)
    return registry, per_claim


# ---------------------------------------------------------------------------- blocks


def _grid_style(extra: list | None = None) -> TableStyle:
    return TableStyle(
        [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            *(extra or []),
        ]
    )


def _bullet_para(text: str, st: dict[str, ParagraphStyle]) -> Paragraph:
    return Paragraph(text, st["bullet"], bulletText="–")


def _bullet_list(items: list[Any], st: dict[str, ParagraphStyle]) -> list:
    seen: list[str] = []
    for item in items:
        text = _cut(item, FIELD_MAX)
        if text and text not in seen:
            seen.append(text)
    if not seen:
        return [_p("None recorded.", st["muted"])]
    out = []
    for text in seen:
        try:
            out.append(_bullet_para(_t(text), st))
        except Exception:  # pragma: no cover - defensive
            out.append(_p(_t(text), st["body"]))
    return out


def _callout(markup: str, st: dict[str, ParagraphStyle], *, strong: bool = True) -> Table:
    """A note with a lime marker on the left and a quiet tint, readable in greyscale."""
    table = Table([[_p(markup, st["body"])]], colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SUBTLE),
                ("LINEBEFORE", (0, 0), (0, -1), 3 if strong else 1.5, BRAND),
                ("BOX", (0, 0), (-1, -1), 0.5, HAIR),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return table


def _not_proof(note: str, st: dict[str, ParagraphStyle]) -> Table:
    label = f'<font name="{_fonts()["semi"]}" size="7.5" color="#2d5a0f">EVIDENCE, NOT PROOF</font>'
    return _callout(f"{label}<br/>{note}", st)


def _kv_table(rows: list[tuple[str, str]], st: dict[str, ParagraphStyle]) -> Table | None:
    data = [[_p(_t(k).upper(), st["label"]), _p(v, st["body"])] for k, v in rows if v]
    if not data:
        return None
    table = Table(data, colWidths=[34 * mm, CONTENT_W - 34 * mm])
    table.setStyle(
        _grid_style(
            [
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, HAIR),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _passage(
    number: int, item: dict[str, Any], st: dict[str, ParagraphStyle]
) -> Table:
    stance = STANCE_WORDS.get(str(item.get("stance") or ""), "Unclear")
    publisher = _cut(item.get("publisher") or "Unknown publisher", 80)
    date = _cut(item.get("date") or "date not recorded", 40)
    rows: list = [
        _p(
            f"<b>{_t(publisher)}</b>"
            f'<font color="#5b6358">  ·  {_t(stance)}  ·  {_t(date)}</font>',
            st["body"],
        )
    ]
    if item.get("title"):
        rows.append(_p(_t(_cut(item["title"], 200)), st["muted"]))
    if item.get("passage"):
        rows.append(Spacer(1, 3))
        rows.append(_p(f"“{_t(_cut(item['passage'], PASSAGE_MAX))}”", st["quote"]))
    else:
        rows.append(
            _p("No passage is quoted: it could not be checked against the page.", st["muted"])
        )
    if _is_web(item.get("url")):
        rows.append(_p(_link(item["url"], _short_url(str(item["url"]).strip())), st["small"]))
    inner = Table([[r] for r in rows], colWidths=[CONTENT_W - 14 * mm])
    inner.setStyle(_grid_style([("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    ref = Table([[_p(f"[{number}]", st["ref"])]], colWidths=[10 * mm])
    ref.setStyle(
        _grid_style(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SUBTLE),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    outer = Table([[ref, inner]], colWidths=[14 * mm, CONTENT_W - 14 * mm])
    outer.setStyle(_grid_style([("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return outer


def _claim_blocks(
    index: int,
    claim: dict[str, Any],
    refs: list[tuple[int, dict[str, Any]]],
    st: dict[str, ParagraphStyle],
) -> list:
    word, hex_colour = _result(claim)
    outcome = claim.get("outcome") if isinstance(claim.get("outcome"), dict) else None
    result = str(claim.get("result") or "")

    heading = Table(
        [
            [
                VerdictIcon(result),
                [
                    _p(
                        f'CLAIM {index}  ·  <font color="{hex_colour}">{_t(word).upper()}</font>',
                        st["eyebrow"],
                    ),
                    _p(_t(_cut(claim.get("text"), CLAIM_MAX)), st["claim"]),
                ],
            ]
        ],
        colWidths=[15 * mm, CONTENT_W - 15 * mm],
    )
    heading.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SUBTLE),
                ("LINEBEFORE", (0, 0), (0, -1), 3, BRAND),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 10),
                ("LEFTPADDING", (1, 0), (1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    heading.keepWithNext = 1

    rows: list[tuple[str, str]] = [("Result", _t(claim.get("result_words") or word))]
    if outcome and outcome.get("headline"):
        rows.append(("Outcome", f"<b>{_t(_cut(outcome['headline'], FIELD_MAX))}</b>"))
        if outcome.get("why"):
            rows.append(("Why", _t(_cut(outcome["why"], FIELD_MAX))))
        if outcome.get("next_step"):
            rows.append(("What to do next", _t(_cut(outcome["next_step"], FIELD_MAX))))
    elif isinstance(claim.get("why_undecided"), dict) and claim["why_undecided"].get("why"):
        rows.append(("Why", _t(_cut(claim["why_undecided"]["why"], FIELD_MAX))))
        if claim["why_undecided"].get("next_step"):
            step = _cut(claim["why_undecided"]["next_step"], FIELD_MAX)
            rows.append(("What to do next", _t(step)))
    strength = (claim.get("evidence_strength") or {}).get("label")
    if strength:
        rows.append(("Evidence strength", _t(_cut(strength, FIELD_MAX))))
    if claim.get("statement"):
        rows.append(("Summary of evidence", _t(_cut(claim["statement"], FIELD_MAX))))

    parts: list = [CondPageBreak(75 * mm), heading]
    details = _kv_table(rows, st)
    if details is not None:
        parts.append(details)

    groups = (
        ("What supports it", [r for r in refs if r[1].get("stance") == "SUPPORTS"]),
        ("What challenges it", [r for r in refs if r[1].get("stance") == "CONTRADICTS"]),
        ("Context", [r for r in refs if r[1].get("stance") not in {"SUPPORTS", "CONTRADICTS"}]),
    )
    if not refs:
        parts += [
            _p("EVIDENCE", st["sub"]),
            _p("No sources were found for this claim.", st["muted"]),
            Spacer(1, 4),
        ]
        groups = ()
    for title, items in groups:
        if not items and title == "Context":
            continue
        parts.append(_p(_t(title).upper(), st["sub"]))
        if not items:
            parts += [_p("No passage was found.", st["muted"]), Spacer(1, 4)]
            continue
        parts += [_passage(n, item, st) for n, item in items]

    if claim.get("limitations"):
        parts.append(_p("LIMITS FOR THIS CLAIM", st["sub"]))
        parts += _bullet_list(list(claim["limitations"]), st)
    parts.append(Spacer(1, 6 * mm))
    return parts


def _tally(claims: list[dict[str, Any]]) -> str:
    if not claims:
        return "No claims were recorded for this case."
    counts: dict[str, int] = {}
    for claim in claims:
        word = _result(claim)[0].lower()
        counts[word] = counts.get(word, 0) + 1
    noun = "claim" if len(claims) == 1 else "claims"
    parts = ", ".join(f"{n} {w}" for w, n in counts.items())
    return f"This report covers {len(claims)} {noun}: {parts}."


def _glance_table(claims: list[dict[str, Any]], st: dict[str, ParagraphStyle]) -> Table:
    head = [_p(x, st["th"]) for x in ("NO.", "CLAIM", "RESULT", "STRENGTH", "SOURCES")]
    data = [head]
    for i, claim in enumerate(claims, 1):
        level = str((claim.get("evidence_strength") or {}).get("level") or "")
        data.append(
            [
                _p(str(i), st["ref"]),
                _p(_t(_cut(claim.get("text"), 220)), st["cell"]),
                _p(f"<b>{_t(_result(claim)[0])}</b>", st["cell"]),
                _p(STRENGTH_SHORT.get(level, "Not rated"), st["cell"]),
                _p(str(len([s for s in claim.get("sources") or [] if isinstance(s, dict)])),
                   st["cell"]),
            ]
        )
    widths = [11 * mm, 87 * mm, 28 * mm, 25 * mm, 19 * mm]
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(_data_table_style(len(data)))
    return table


def _data_table_style(rows: int) -> TableStyle:
    cmds: list = [
        ("BACKGROUND", (0, 0), (-1, 0), NIGHT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, BRAND),
    ]
    cmds += [("BACKGROUND", (0, r), (-1, r), SUBTLE) for r in range(2, rows, 2)]
    return TableStyle(cmds)


def _sources_table(registry: list[dict[str, Any]], st: dict[str, ParagraphStyle]) -> Table:
    heads = ("NO.", "PUBLISHER", "TITLE", "DATE", "STANCE", "LINK")
    data = [[_p(h, st["th"]) for h in heads]]
    for src in registry:
        stance = " / ".join(STANCE_SHORT.get(s, "Unclear") for s in src["stances"])
        link = (
            _p(_link(src["url"], _short_url(src["url"], 40)), st["cell"])
            if src["url"]
            else _p("not available", st["small"])
        )
        data.append(
            [
                _p(f"[{src['n']}]", st["ref"]),
                _p(f"<b>{_t(_cut(src['publisher'] or 'Unknown', 60))}</b>", st["cell"]),
                _p(_t(_cut(src["title"], 160)) or "—", st["cell"]),
                _p(_t(_cut(src["date"], 30)) or "n/r", st["cell"]),
                _p(_t(stance), st["cell"]),
                link,
            ]
        )
    widths = [12 * mm, 30 * mm, 48 * mm, 20 * mm, 23 * mm, 37 * mm]
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(_data_table_style(len(data)))
    return table


def _reviewer_block(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> list:
    reviewer = report.get("reviewer_decision") or {}
    inner_w = CONTENT_W - 2 * 14
    gap = 10 * mm
    col = (inner_w - gap) / 2

    def fields(left: str, right: str | None = None, height: float = 11 * mm) -> Table:
        widths = [col, gap, col] if right else [inner_w]
        blank = ["", "", ""] if right else [""]
        labels = [_p(left, st["small"])] + (["", _p(right, st["small"])] if right else [])
        table = Table([blank, labels], colWidths=widths, rowHeights=[height, 13])
        cmds: list = [("LINEBELOW", (0, 0), (0, 0), 0.7, INK)]
        if right:
            cmds.append(("LINEBELOW", (2, 0), (2, 0), 0.7, INK))
        table.setStyle(_grid_style(cmds + [("TOPPADDING", (0, 1), (-1, 1), 3)]))
        return table

    options = ("Publish", "Do not publish", "Needs more checking")
    boxes = Table(
        [[CheckBox(), _p(o, st["body"])] for o in options],
        colWidths=[8 * mm, 60 * mm],
    )
    boxes.setStyle(
        _grid_style(
            [("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        )
    )
    decision = Table(
        [[_p("DECISION (TICK ONE)", st["label"])], [boxes]],
        colWidths=[inner_w],
    )
    decision.setStyle(_grid_style([("BOTTOMPADDING", (0, 0), (0, 0), 5)]))

    rows: list = [
        _p("YOU DECIDE", st["eyebrow"]),
        _p("Agent Zero gathered the evidence. A person decides what to do with it.",
           st["headline"]),
    ]
    if reviewer.get("note"):
        rows.append(Spacer(1, 2))
        rows.append(_p(_t(_cut(reviewer["note"], 300)), st["muted"]))
    rows += [
        Spacer(1, 5),
        fields("Reviewer name", "Role"),
        Spacer(1, 3),
        fields("Organisation", "Date"),
        Spacer(1, 8),
        decision,
        Spacer(1, 4),
        fields("Signature"),
    ]
    box = Table([[rows]], colWidths=[CONTENT_W])
    box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, INK),
                ("LINEABOVE", (0, 0), (-1, 0), 3, BRAND),
                ("LEFTPADDING", (0, 0), (-1, -1), 14),
                ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                ("TOPPADDING", (0, 0), (-1, -1), 14),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    return [box]


def _cover_blocks(
    report: dict[str, Any],
    claims: list[dict[str, Any]],
    source_count: int,
    st: dict[str, ParagraphStyle],
) -> list:
    def cell(label: str, value: str, *, mono: bool = False) -> list:
        f = _fonts()
        face = f["mono"] if mono else f["semi"]
        return [
            _p(_t(label).upper(), st["label"]),
            Spacer(1, 2),
            _p(f'<font name="{face}" size="10">{_t(value)}</font>', st["body"]),
        ]

    third = CONTENT_W / 3
    facts = Table(
        [
            [
                cell("Case reference", str(report.get("reference") or "not recorded"), mono=True),
                cell("Date opened", _when(report.get("date"), time=False)),
                cell("Report generated", _when(report.get("generated_at"))),
            ],
            [
                cell("Status", _status_words(report)),
                cell("Claims checked", str(len(claims))),
                cell("Sources cited", str(source_count)),
            ],
        ],
        colWidths=[third] * 3,
    )
    facts.setStyle(
        _grid_style(
            [
                ("LINEABOVE", (0, 0), (-1, -1), 0.5, LINE),
                ("LINEBELOW", (0, -1), (-1, -1), 0.5, LINE),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )

    blocks: list = [facts, Spacer(1, 9 * mm), _p("VERDICT SUMMARY", st["eyebrow"])]
    blocks.append(HRFlowable(width="100%", thickness=0.5, color=LINE, spaceBefore=1, spaceAfter=6))
    if not claims:
        blocks.append(_p("No claims were recorded for this case.", st["body"]))
    else:
        rows = []
        for claim in claims[:COVER_CLAIMS]:
            word, hex_colour = _result(claim)
            rows.append(
                [
                    VerdictIcon(str(claim.get("result") or "")),
                    [
                        _p(f'<font color="{hex_colour}">{_t(word).upper()}</font>', st["eyebrow"]),
                        _p(_t(_cut(claim.get("text"), 150)), st["claim"]),
                    ],
                ]
            )
        table = Table(rows, colWidths=[15 * mm, CONTENT_W - 15 * mm])
        table.setStyle(
            _grid_style(
                [
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, HAIR),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        blocks.append(table)
        if len(claims) > COVER_CLAIMS:
            more = len(claims) - COVER_CLAIMS
            blocks += [
                Spacer(1, 4),
                _p(f"+ {more} more claim{'s' if more != 1 else ''}. See section 2.", st["muted"]),
            ]
    note = _t(report.get("evidence_not_proof") or NOT_PROOF)
    blocks += [
        Spacer(1, 9 * mm),
        _not_proof(note, st),
    ]
    return blocks


# ---------------------------------------------------------------------------- page chrome


class _NumberedCanvas(Canvas):
    """Two-pass canvas: pages are held back so every footer can say "Page X of Y"."""

    def __init__(self, *args: Any, ctx: dict[str, str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._ctx = ctx
        self._saved: list[dict[str, Any]] = []

    def showPage(self) -> None:  # noqa: N802 - ReportLab API
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self._chrome(total)
            super().showPage()
        super().save()

    # -- drawing
    def _chrome(self, total: int) -> None:
        self.saveState()
        if self._pageNumber == 1:
            self._cover_band()
        else:
            self._running_header()
        self._footer(total)
        self.restoreState()

    def _logo(self, x: float, y: float, w: float, h: float) -> None:
        logo = ASSETS / "logo.png"
        if logo.exists():
            self.drawImage(str(logo), x, y, width=w, height=h, mask="auto",
                           preserveAspectRatio=True, anchor="sw")

    def _cover_band(self) -> None:
        f, c = _fonts(), self
        top = PAGE_H - COVER_BAND_H
        c.setFillColor(NIGHT)
        c.rect(0, top, PAGE_W, COVER_BAND_H, stroke=0, fill=1)
        # Quiet concentric rings, an echo of the logo mark.
        c.setStrokeColor(colors.HexColor("#17231a"))
        c.setLineWidth(0.8)
        c.saveState()
        clip = c.beginPath()
        clip.rect(0, top, PAGE_W, COVER_BAND_H)
        c.clipPath(clip, stroke=0, fill=0)
        for radius in (34, 52, 70, 88):
            c.circle(PAGE_W - 22 * mm, PAGE_H - 30 * mm, radius * mm * 0.8, stroke=1, fill=0)
        c.restoreState()
        c.setFillColor(BRAND)
        c.rect(0, top - 1.6, PAGE_W, 1.6, stroke=0, fill=1)
        self._logo(MARGIN - 6 * mm, PAGE_H - 40 * mm, 56 * mm, 28 * mm)
        c.setFillColor(BRAND)
        c.setFont(f["semi"], 8)
        c.drawString(MARGIN, top + 40 * mm, "VERIFICATION DOSSIER")
        c.setFillColor(colors.white)
        c.setFont(f["bold"], 36)
        c.drawString(MARGIN, top + 25 * mm, "Evidence report")
        c.setFillColor(colors.HexColor("#b8c2b4"))
        c.setFont(f["mono"], 11)
        c.drawString(MARGIN, top + 15 * mm, f"Case {self._ctx['reference']}")
        c.setFillColor(BRAND)
        c.setFont(f["medium"], 9)
        c.drawString(MARGIN, top + 6 * mm, "AI investigates. Humans decide.")

    def _running_header(self) -> None:
        f, c = _fonts(), self
        top = PAGE_H - RUN_HEADER_H
        c.setFillColor(NIGHT)
        c.rect(0, top, PAGE_W, RUN_HEADER_H, stroke=0, fill=1)
        c.setFillColor(BRAND)
        c.rect(0, top - 0.9, PAGE_W, 0.9, stroke=0, fill=1)
        self._logo(MARGIN - 4 * mm, top + 0.5 * mm, 24 * mm, 12 * mm)
        c.setFillColor(colors.HexColor("#b8c2b4"))
        c.setFont(f["regular"], 7.5)
        c.drawRightString(PAGE_W - MARGIN, top + 4.8 * mm,
                          f"Evidence report  ·  {self._ctx['reference']}")

    def _footer(self, total: int) -> None:
        f, c = _fonts(), self
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(MARGIN, FOOTER_RULE_Y, PAGE_W - MARGIN, FOOTER_RULE_Y)
        c.setFillColor(MUTED)
        c.setFont(f["medium"], 7.5)
        c.drawString(MARGIN, FOOTER_RULE_Y - 4.8 * mm, "Agent Zero  ·  Sinaps Technology")
        c.drawRightString(PAGE_W - MARGIN, FOOTER_RULE_Y - 4.8 * mm,
                          f"Page {self._pageNumber} of {total}")
        c.setFont(f["regular"], 7)
        c.drawString(MARGIN, FOOTER_RULE_Y - 8.4 * mm,
                     "Prepared for the requester. Verify before publishing.")
        c.drawRightString(PAGE_W - MARGIN, FOOTER_RULE_Y - 8.4 * mm,
                          f"Generated {self._ctx['generated']}")


# ---------------------------------------------------------------------------- entry point


def render_report_pdf(report: dict[str, Any]) -> bytes:
    """The report as PDF bytes."""
    st = _styles()
    claims = [c for c in report.get("claims") or [] if isinstance(c, dict)]
    registry, per_claim = _collect_sources(claims)
    ctx = {
        "reference": _cut(report.get("reference") or "", 40),
        "generated": _when(report.get("generated_at")),
    }

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=RUN_HEADER_H + 12 * mm,
        bottomMargin=BOTTOM_MARGIN,
        title=f"Agent Zero evidence report {report.get('reference') or ''}".strip(),
        author="Agent Zero, Sinaps Technology",
        subject="Evidence report",
        creator="Agent Zero",
    )
    pad = dict(leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    cover = Frame(MARGIN, BOTTOM_MARGIN, CONTENT_W,
                  PAGE_H - COVER_BAND_H - 12 * mm - BOTTOM_MARGIN, id="cover", **pad)
    body = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body", **pad)
    doc.addPageTemplates(
        [PageTemplate(id="cover", frames=[cover]), PageTemplate(id="body", frames=[body])]
    )

    story: list = [NextPageTemplate("body")]
    story += _cover_blocks(report, claims, len(registry), st)
    story.append(PageBreak())

    # 1. Summary
    story.append(SectionHead(1, "Summary"))
    if report.get("summary"):
        story += [_p(_t(_cut(report["summary"], 1200)), st["lead"]), Spacer(1, 5)]
    story.append(_p(_t(_tally(claims)), st["lead"]))
    if claims:
        story += [Spacer(1, 6 * mm), _glance_table(claims, st)]
    note = _t(report.get("evidence_not_proof") or NOT_PROOF)
    story += [Spacer(1, 6 * mm), _not_proof(note, st)]

    # 2. Claims and evidence
    story.append(SectionHead(2, "Claims and evidence"))
    if claims:
        for i, (claim, refs) in enumerate(zip(claims, per_claim, strict=True), 1):
            story += _claim_blocks(i, claim, refs, st)
    else:
        story.append(_p("No claims were recorded for this case.", st["body"]))

    # 3. Sources
    story.append(CondPageBreak(60 * mm))
    story.append(SectionHead(3, "Sources"))
    if registry:
        story += [
            _p("Numbers match the references [1], [2] used beside each passage.", st["keepnote"]),
            Spacer(1, 4),
            _sources_table(registry, st),
        ]
    else:
        story.append(_p("No sources were recorded for this case.", st["body"]))

    # 4. What was not checked
    story.append(SectionHead(4, "What was not checked"))
    story += _bullet_list(list(report.get("not_checked") or []), st)

    # 5. Limitations
    story.append(SectionHead(5, "Limitations"))
    story += _bullet_list(list(report.get("limitations") or []), st)

    # 6. Method
    method = report.get("method") or {}
    found, read = method.get("sources_discovered"), method.get("sources_read")
    method_block: list = [
        SectionHead(6, "Method"),
        _p(
            "Agent Zero searches public records, news and earlier fact-checks, reads the pages "
            "it finds, and compares them with the claim. Its rules, not a model, decide the "
            "result.",
            st["body"],
        ),
        Spacer(1, 4),
    ]
    facts = _kv_table(
        [
            ("Sources found", _t(found if found is not None else "not recorded")),
            ("Sources read", _t(read if read is not None else "not recorded")),
            ("Sources cited", _t(len(registry))),
        ],
        st,
    )
    if facts is not None:
        method_block.append(facts)
    story.append(KeepTogether(method_block))

    # 7. Reviewer decision
    story.append(CondPageBreak(110 * mm))
    story.append(KeepTogether([SectionHead(7, "Reviewer decision"), *_reviewer_block(report, st)]))

    doc.build(story, canvasmaker=lambda *a, **k: _NumberedCanvas(*a, ctx=ctx, **k))
    return buffer.getvalue()
