"""Render a report dict as a branded Agent Zero PDF.

Pure Python (ReportLab), so the server needs no browser or system libraries. The Geist fonts
(SIL Open Font License, see assets/GEIST-OFL.txt) are bundled, so Kiswahili and other
Latin-script text renders the same everywhere. Every value from the case is escaped before it
reaches ReportLab's markup, and only http and https URLs become links.
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    KeepTogether,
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
LINE = colors.HexColor("#e3e5dd")
SUBTLE = colors.HexColor("#f2f3ee")
BRAND = colors.HexColor("#a3ff47")
BRAND_INK = colors.HexColor("#2d5a0f")
BRAND_SOFT = colors.HexColor("#e9ffd0")

# Result tones: (background, text). A colour is always paired with words, never alone.
TONES = {
    "SUPPORTED": ("#e3f5e8", "#17603a"),
    "CONTRADICTED": ("#fbe5e2", "#922e27"),
    "PARTLY_TRUE": ("#fbf0cf", "#7a5410"),
    "MISLEADING": ("#fbf0cf", "#7a5410"),
    "NOT_VERIFIABLE": ("#e8e9f8", "#3f4585"),
}
NEUTRAL = ("#e8eaee", "#4a505a")
STANCE_WORDS = {
    "SUPPORTS": "Supports the claim",
    "CONTRADICTS": "Challenges the claim",
    "CONTEXT": "Adds context",
    "UNCLEAR": "Unclear",
}

PAGE_W, PAGE_H = A4
MARGIN = 18 * mm
HEADER_H = 22 * mm


@lru_cache(maxsize=1)
def _fonts() -> str:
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
        return "Geist"
    except Exception:  # pragma: no cover - only when the assets are missing
        return "Helvetica"


def _styles() -> dict[str, ParagraphStyle]:
    base = _fonts()
    geist = base == "Geist"
    semi = "Geist-SemiBold" if geist else "Helvetica-Bold"
    bold = "Geist-Bold" if geist else "Helvetica-Bold"
    italic = "Geist-Italic" if geist else "Helvetica-Oblique"
    mono = "GeistMono" if geist else "Courier"
    body = ParagraphStyle("body", fontName=base, fontSize=9.5, leading=14, textColor=INK)
    return {
        "body": body,
        "muted": ParagraphStyle("muted", parent=body, textColor=MUTED, fontSize=8.5, leading=12),
        "small": ParagraphStyle("small", parent=body, textColor=MUTED, fontSize=7.5, leading=10),
        "eyebrow": ParagraphStyle(
            "eyebrow", parent=body, fontName=semi, fontSize=7.5, leading=10,
            textColor=BRAND_INK, spaceAfter=2,
        ),
        "title": ParagraphStyle("title", parent=body, fontName=bold, fontSize=20, leading=24),
        "h2": ParagraphStyle(
            "h2", parent=body, fontName=bold, fontSize=12.5, leading=16, spaceBefore=12,
            spaceAfter=6,
        ),
        "claim": ParagraphStyle("claim", parent=body, fontName=semi, fontSize=12, leading=16),
        "headline": ParagraphStyle(
            "headline", parent=body, fontName=bold, fontSize=10.5, leading=14
        ),
        "label": ParagraphStyle("label", parent=body, fontName=semi, fontSize=8, leading=10),
        "quote": ParagraphStyle(
            "quote", parent=body, fontName=italic, fontSize=9, leading=13, textColor=INK
        ),
        "mono": ParagraphStyle("mono", parent=body, fontName=mono, fontSize=8, leading=10),
        "bullet": ParagraphStyle(
            "bullet", parent=body, leftIndent=10, bulletIndent=0, spaceAfter=2, alignment=TA_LEFT
        ),
    }


def _t(value: object) -> str:
    return escape("" if value is None else str(value))


def _link(url: object, label: object | None = None) -> str:
    text = str(url or "")
    shown = _t(label if label else text)
    if text.lower().startswith(("http://", "https://")):
        return f'<link href="{escape(text, {chr(34): "&quot;"})}" color="#2d5a0f">{shown}</link>'
    return shown or "not recorded"


def _when(value: object) -> str:
    if not value:
        return "not recorded"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.strftime("%d %B %Y, %H:%M UTC")
    except ValueError:
        return str(value)


def _bullets(items: list[Any], st: dict[str, ParagraphStyle]) -> list:
    if not items:
        return [Paragraph("None recorded.", st["muted"])]
    seen: list[str] = []
    for item in items:
        text = str(item).strip()
        if text and text not in seen:
            seen.append(text)
    return [Paragraph(_t(text), st["bullet"], bulletText="•") for text in seen]


def _pill(text: str, tone: tuple[str, str], st: dict[str, ParagraphStyle]) -> Table:
    bg, fg = tone
    label = ParagraphStyle("pill", parent=st["label"], textColor=colors.HexColor(fg))
    table = Table([[Paragraph(_t(text).upper(), label)]], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROUNDEDCORNERS", [3, 3, 3, 3]),
            ]
        )
    )
    return table


def _card(rows: list, *, background=colors.white, border=LINE, pad: float = 10) -> Table:
    table = Table([[row] for row in rows], colWidths=[PAGE_W - 2 * MARGIN])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), background),
                ("BOX", (0, 0), (-1, -1), 0.6, border),
                ("LEFTPADDING", (0, 0), (-1, -1), pad),
                ("RIGHTPADDING", (0, 0), (-1, -1), pad),
                ("TOPPADDING", (0, 0), (0, 0), pad),
                ("BOTTOMPADDING", (0, -1), (-1, -1), pad),
                ("TOPPADDING", (0, 1), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -2), 3),
                ("ROUNDEDCORNERS", [6, 6, 6, 6]),
            ]
        )
    )
    return table


def _source_block(item: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    publisher = item.get("publisher") or "Unknown publisher"
    stance = STANCE_WORDS.get(str(item.get("stance") or ""), str(item.get("stance") or "Unclear"))
    head = (
        f'<font name="{st["label"].fontName}">{_t(publisher)}</font>'
        f'<font color="#5b6358">  ·  {_t(stance)}  ·  {_t(item.get("date") or "date not recorded")}'
        "</font>"
    )
    rows: list = [Paragraph(head, st["body"])]
    if item.get("title"):
        rows.append(Paragraph(_t(item["title"]), st["muted"]))
    passage = item.get("passage")
    if passage:
        text = str(passage)
        text = text if len(text) <= 700 else text[:700].rsplit(" ", 1)[0] + " …"
        rows.append(Paragraph(f"“{_t(text)}”", st["quote"]))
    else:
        rows.append(Paragraph("No passage is quoted: it could not be checked against the page.",
                              st["muted"]))
    if str(item.get("url") or "").lower().startswith(("http://", "https://")):
        rows.append(Paragraph(_link(item["url"]), st["small"]))
    table = Table([[r] for r in rows], colWidths=[PAGE_W - 2 * MARGIN - 24])
    accent = {
        "SUPPORTS": colors.HexColor("#17603a"),
        "CONTRADICTS": colors.HexColor("#922e27"),
    }.get(str(item.get("stance") or ""), LINE)
    table.setStyle(
        TableStyle(
            [
                ("LINEBEFORE", (0, 0), (0, -1), 2, accent),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )
    return table


def _claim_section(index: int, claim: dict[str, Any], st: dict[str, ParagraphStyle]) -> list:
    tone = TONES.get(str(claim.get("result") or ""), NEUTRAL)
    outcome = claim.get("outcome") if isinstance(claim.get("outcome"), dict) else None
    result_label = claim.get("result_words") or "No result"
    head: list = [
        Paragraph(f"CLAIM {index}", st["eyebrow"]),
        Paragraph(_t(claim.get("text")), st["claim"]),
        Spacer(1, 4),
        _pill(str(result_label), tone, st),
    ]
    if outcome and outcome.get("headline"):
        head.append(Paragraph(_t(outcome["headline"]), st["headline"]))
        if outcome.get("why"):
            head.append(Paragraph(_t(outcome["why"]), st["body"]))
        if outcome.get("next_step"):
            head.append(
                Paragraph(f"<b>What to do next:</b> {_t(outcome['next_step'])}", st["body"])
            )
    elif isinstance(claim.get("why_undecided"), dict) and claim["why_undecided"].get("why"):
        head.append(Paragraph(_t(claim["why_undecided"]["why"]), st["body"]))
    strength = (claim.get("evidence_strength") or {}).get("label")
    if strength:
        head.append(Paragraph(f"<b>Evidence strength:</b> {_t(strength)}", st["muted"]))
    if claim.get("statement"):
        head.append(Spacer(1, 2))
        head.append(Paragraph(f"<b>Summary of the evidence:</b> {_t(claim['statement'])}",
                              st["body"]))
    parts: list = [CondPageBreak(60 * mm), _card(head)]
    sources = [s for s in claim.get("sources") or [] if isinstance(s, dict)]
    groups = (
        ("What supports it", [s for s in sources if s.get("stance") == "SUPPORTS"]),
        ("What challenges it", [s for s in sources if s.get("stance") == "CONTRADICTS"]),
        ("Context", [s for s in sources if s.get("stance") not in {"SUPPORTS", "CONTRADICTS"}]),
    )
    for title, items in groups:
        if not items and title == "Context":
            continue
        heading = [Spacer(1, 6), Paragraph(title, st["label"]), Spacer(1, 3)]
        if not items:
            parts.append(KeepTogether([*heading, Paragraph("No passage was found.", st["muted"])]))
            continue
        # A heading never sits alone at the foot of a page: it travels with its first source.
        parts.append(KeepTogether([*heading, _source_block(items[0], st), Spacer(1, 5)]))
        for item in items[1:]:
            parts.append(KeepTogether([_source_block(item, st), Spacer(1, 5)]))
    if claim.get("limitations"):
        parts.append(Paragraph("Limits for this claim", st["label"]))
        parts.extend(_bullets(list(claim["limitations"]), st))
    parts.append(Spacer(1, 10))
    return parts


def _summary_table(claims: list[dict[str, Any]], st: dict[str, ParagraphStyle]) -> Table:
    rows = [[Paragraph("Claim", st["label"]), Paragraph("Result", st["label"])]]
    for claim in claims:
        label = claim.get("result_words") or "No result"
        rows.append(
            [Paragraph(_t(claim.get("text")), st["body"]), Paragraph(_t(label), st["body"])]
        )
    width = PAGE_W - 2 * MARGIN
    table = Table(rows, colWidths=[width * 0.68, width * 0.32], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SUBTLE),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def _review_box(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    reviewer = report.get("reviewer_decision") or {}
    line = Table([[""]], colWidths=[PAGE_W - 2 * MARGIN - 24], rowHeights=[16])
    line.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.6, INK)]))
    rows: list = [
        Paragraph("YOU DECIDE", st["eyebrow"]),
        Paragraph("Agent Zero gathered the evidence. A person decides what to do with it.",
                  st["headline"]),
    ]
    if reviewer.get("note"):
        rows.append(Paragraph(_t(reviewer["note"]), st["muted"]))
    for label in ("Reviewed by (name and role)", "Date", "Decision"):
        rows += [Spacer(1, 4), Paragraph(label, st["small"]), line]
    return _card(rows, background=BRAND_SOFT, border=colors.HexColor("#c8e8a4"), pad=12)


def _decorate(report: dict[str, Any]):
    reference = str(report.get("reference") or "")
    generated = _when(report.get("generated_at"))
    base = _fonts()

    def draw(canvas, doc) -> None:
        canvas.saveState()
        # Night header band with the logo and a thin lime rule.
        canvas.setFillColor(NIGHT)
        canvas.rect(0, PAGE_H - HEADER_H, PAGE_W, HEADER_H, stroke=0, fill=1)
        canvas.setFillColor(BRAND)
        canvas.rect(0, PAGE_H - HEADER_H - 1.2, PAGE_W, 1.2, stroke=0, fill=1)
        logo = ASSETS / "logo.png"
        if logo.exists():
            canvas.drawImage(str(logo), MARGIN, PAGE_H - HEADER_H + 5 * mm, width=24 * mm,
                             height=12 * mm, mask="auto", preserveAspectRatio=True)
        canvas.setFillColor(colors.white)
        canvas.setFont(base if base != "Geist" else "Geist-SemiBold", 9)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - HEADER_H + 12 * mm, "Evidence report")
        canvas.setFillColor(colors.HexColor("#b8c2b4"))
        canvas.setFont("GeistMono" if base == "Geist" else "Courier", 8)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - HEADER_H + 7 * mm, reference)
        # Footer.
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, 14 * mm, PAGE_W - MARGIN, 14 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont(base, 7)
        canvas.drawString(MARGIN, 9.5 * mm,
                          "Agent Zero by Sinaps Technology · AI investigates. Humans decide.")
        canvas.drawRightString(PAGE_W - MARGIN, 9.5 * mm,
                               f"{reference} · Generated {generated} · Page {doc.page}")
        canvas.restoreState()

    return draw


def render_report_pdf(report: dict[str, Any]) -> bytes:
    """The report as PDF bytes."""
    st = _styles()
    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=HEADER_H + 10 * mm,
        bottomMargin=20 * mm,
        title=f"Agent Zero evidence report {report.get('reference') or ''}".strip(),
        author="Agent Zero, Sinaps Technology",
        subject="Evidence report",
        creator="Agent Zero",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=_decorate(report))])

    claims = [c for c in report.get("claims") or [] if isinstance(c, dict)]
    method = report.get("method") or {}
    story: list = [
        Paragraph("EVIDENCE REPORT", st["eyebrow"]),
        Paragraph(f"Case {_t(report.get('reference'))}", st["title"]),
        Spacer(1, 4),
        Paragraph(
            f"Case opened {_t(_when(report.get('date')))}  ·  "
            f"Status: {_t(str(report.get('case_status') or '').replace('_', ' ').lower())}",
            st["muted"],
        ),
        Spacer(1, 10),
    ]
    if report.get("evidence_not_proof"):
        story.append(
            _card([Paragraph(_t(report["evidence_not_proof"]), st["body"])],
                  background=SUBTLE, border=LINE)
        )
        story.append(Spacer(1, 8))
    if report.get("summary"):
        story += [Paragraph("Summary", st["h2"]), Paragraph(_t(report["summary"]), st["body"])]
    if claims:
        story += [Paragraph("At a glance", st["h2"]), _summary_table(claims, st)]
        story.append(Paragraph("Claims and evidence", st["h2"]))
        for index, claim in enumerate(claims, 1):
            story += _claim_section(index, claim, st)
    else:
        story.append(Paragraph("No claims were recorded for this case.", st["body"]))

    story.append(Paragraph("What was not checked", st["h2"]))
    story += _bullets(list(report.get("not_checked") or []), st)
    story.append(Paragraph("Limitations", st["h2"]))
    story += _bullets(list(report.get("limitations") or []), st)

    story.append(Paragraph("How this check was run", st["h2"]))
    found, read = method.get("sources_discovered"), method.get("sources_read")
    facts = [
        f"Sources found: {_t(found if found is not None else 'not recorded')}; "
        f"sources read: {_t(read if read is not None else 'not recorded')}.",
        "Agent Zero searches public records, news and earlier fact-checks, reads the pages it "
        "finds, and compares them with the claim. Its rules, not a model, decide the result.",
    ]
    story += [Paragraph(text, st["bullet"], bulletText="•") for text in facts]
    story += [Spacer(1, 12), KeepTogether([_review_box(report, st)])]
    doc.build(story)
    return buffer.getvalue()
