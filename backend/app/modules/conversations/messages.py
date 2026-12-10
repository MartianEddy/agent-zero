"""User-facing WhatsApp copy, in English and Kiswahili.

Pure functions only: no database, network, or settings access. Keep wording here so
tone, formatting and length are reviewed in one place. WhatsApp renders ``*bold*`` and
``_italic_``; messages must stay well under the 4,096-character limit.

Language: every function takes ``language`` ("en" or "sw"; "sheng" and "mixed" count as
"sw", because replies use plain Kiswahili, never Sheng). Kiswahili strings follow the UX
document (docs/ux/human-centered-design-v2.md, section 3.3) where it gives wording, keep
sentences short, and use "dai" (claim), "ushahidi" (evidence) and "vyanzo" (sources).

REVIEW STATUS OF KISWAHILI: no string in this file has been reviewed by a native Kiswahili
speaker. The strings copied from the UX document (verdict headlines, evidence strength,
registered/processing, preview, error, unsupported media, the not-proof line, progress
labels, help aliases) are also drafts there. Strings written for this release and needing
review first: the outcome texts (``_OUTCOME_SW``), the not-checked and you-decide lines,
the share card, the sources and history replies, rate-limit and daily-limit, STOP and ALERTS,
the error texts in ``_TEXT`` and the help message. The safety replies live in guardrails.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.modules.investigations.references import parse_reference

MAX_MESSAGE = 3900


def lang_of(language: str | None) -> str:
    """ "sw" for Kiswahili, Sheng or mixed text (replied to in Kiswahili), else "en"."""
    return "sw" if language in {"sw", "sheng"} else "en"


# Labels match frontend/src/app/investigate/presentation.mjs statusPresentation so the
# web and WhatsApp use identical wording. Keep both in sync.
VERDICT_HEADLINES = {
    "SUPPORTED": "Evidence supports this claim",
    "CONTRADICTED": "Evidence challenges this claim",
    "PARTLY_TRUE": "Some parts or meanings are supported",
    "INSUFFICIENT_EVIDENCE": "Not enough evidence yet",
    "NOT_VERIFIABLE": "Not verifiable as a factual claim",
}
VERDICT_HEADLINES_SW = {
    "SUPPORTED": "Ushahidi unaunga dai hili",
    "CONTRADICTED": "Ushahidi unapinga dai hili",
    "PARTLY_TRUE": "Sehemu ya dai inaungwa mkono",
    "INSUFFICIENT_EVIDENCE": "Ushahidi haujatosha bado",
    "NOT_VERIFIABLE": "Dai hili haliwezi kukaguliwa kama ukweli",
}


def verdict_headline(status: str, language: str = "en") -> str:
    table = VERDICT_HEADLINES_SW if lang_of(language) == "sw" else VERDICT_HEADLINES
    return table.get(
        status, "Hakuna matokeo bado" if lang_of(language) == "sw" else "No result yet"
    )


CONFIDENCE_WORDS = {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}

FAILURE_REASONS = {
    "RATE_LIMITED": "Our research tools were too busy for a moment.",
    "QUOTA_EXHAUSTED": "Our research tools were unavailable.",
    "AUTHENTICATION_FAILED": "A technical problem on our side stopped the check.",
    "PROVIDER_UNAVAILABLE": "Our research tools were briefly unavailable.",
    "TIMEOUT": "The check took too long to finish.",
    "INVALID_MODEL_OUTPUT": "One step of the check gave an unusable answer.",
    "BUDGET_EXCEEDED": "The check reached its usage limit.",
    "PIPELINE_ERROR": "Something went wrong while checking.",
    "DERIVATION_FAILED": "I couldn’t read the file you sent.",
    "STORAGE_FAILED": "I couldn’t safely save the research material.",
}
DEFAULT_FAILURE_REASON = "Something went wrong while checking."
FAILURE_REASONS_SW = {
    "RATE_LIMITED": "Zana zetu za utafiti zilikuwa na shughuli nyingi kwa muda.",
    "QUOTA_EXHAUSTED": "Zana zetu za utafiti hazikupatikana.",
    "AUTHENTICATION_FAILED": "Tatizo la kiufundi upande wetu lilizuia ukaguzi.",
    "PROVIDER_UNAVAILABLE": "Zana zetu za utafiti hazikupatikana kwa muda.",
    "TIMEOUT": "Ukaguzi ulichukua muda mrefu mno.",
    "INVALID_MODEL_OUTPUT": "Hatua moja ya ukaguzi ilitoa jibu lisilotumika.",
    "BUDGET_EXCEEDED": "Ukaguzi ulifikia kikomo cha matumizi.",
    "PIPELINE_ERROR": "Kuna kitu kilienda vibaya wakati wa ukaguzi.",
    "DERIVATION_FAILED": "Sikuweza kusoma faili uliyotuma.",
    "STORAGE_FAILED": "Sikuweza kuhifadhi nyenzo za utafiti kwa usalama.",
}
DEFAULT_FAILURE_REASON_SW = "Kuna kitu kilienda vibaya wakati wa ukaguzi."

PROGRESS_LABELS = {
    "RECEIVED": "Waiting in line",
    "PROCESSING": "Getting started",
    "ANALYZING": "Reading your claim",
    "RESEARCHING": "Searching for sources",
    "CORROBORATING": "Comparing what the sources say",
    "GENERATING_BRIEF": "Writing up the result",
}
PROGRESS_LABELS_SW = {
    "RECEIVED": "Inasubiri zamu",
    "PROCESSING": "Inaanza",
    "ANALYZING": "Inasoma dai lako",
    "RESEARCHING": "Inatafuta vyanzo",
    "CORROBORATING": "Inalinganisha vyanzo vinavyosema",
    "GENERATING_BRIEF": "Inaandika matokeo",
}

# Short Swahili command aliases. Applied only when the whole message is the alias
# (optionally followed by a case reference) so ordinary sentences are never rewritten.
COMMAND_ALIASES = {
    "msaada": "help",
    "menu": "help",
    "hali": "status",
    "matokeo": "result",
    "jibu": "result",
    "historia": "history",
    "ghairi": "cancel",
    "jaribu tena": "retry",
    "vyanzo": "sources",
    "mpya": "new",
    "dai jingine": "new",
    "ndiyo": "yes",
    "ndio": "yes",
    "badilisha": "edit",
    "simamisha": "stop",
    "washa arifa": "alerts on",
    "arifa washa": "alerts on",
    "zima arifa": "stop",
}
# "tuma" means both "send" (confirm a preview) and "share". Alone while a preview waits it
# stays a confirmation; otherwise, or with a reference, it is the share command.
_SHARE_ALIAS = "tuma"


@dataclass(frozen=True)
class FindingView:
    status: str
    claim: str
    headline: str
    confidence: str
    confidence_reason: str
    # Optional additive detail from the confidence module, e.g. {"score": 87, ...}.
    # May be missing or malformed; only a plausible number is ever shown.
    confidence_detail: object | None = None


# Emoji and pictographs, removed from quoted and user text: replies never show them.
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0f\u200d]")


def _truncate(text: str, limit: int) -> str:
    """Cut to `limit` characters at a line or word boundary, keeping line breaks."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    cut = cut.rsplit("\n", 1)[0] if "\n" in cut[limit // 2 :] else cut.rsplit(" ", 1)[0]
    return cut.rstrip(",;: \n") + "…"


def clip(text: str, limit: int) -> str:
    """Collapse whitespace, drop emoji and cut at a word boundary."""
    text = " ".join(_EMOJI.sub("", text or "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;: ")
    return (cut or text[: limit - 1]) + "…"


def _ref_label(language: str) -> str:
    return "Kumbukumbu" if lang_of(language) == "sw" else "Ref"


def fit(message: str, reference: str | None = None, language: str = "en") -> str:
    footer = f"\n\n_{_ref_label(language)}: {reference}_" if reference else ""
    body = message.rstrip()
    if len(body) + len(footer) > MAX_MESSAGE:
        body = body[: MAX_MESSAGE - len(footer) - 1].rstrip() + "…"
    return body + footer


_POLITE_TAIL = frozenset({"please", "pls", "plz", "tafadhali", "tafadhalini"})


def strip_politeness(command: str) -> str:
    """ "result please" and "matokeo tafadhali" are the commands "result" and "matokeo"."""
    parts = command.split()
    if 2 <= len(parts) <= 4 and parts[-1].casefold().strip(".!") in _POLITE_TAIL:
        return " ".join(parts[:-1])
    return command


def normalize_command_alias(command: str, *, pending: bool = False) -> str:
    """Map a bare Swahili command (plus optional reference) to its English command.

    ``pending`` is True while a claim preview waits for an answer: a bare "tuma" then
    stays a confirmation instead of becoming SHARE.
    """
    parts = command.strip().split()
    if not parts:
        return command
    first = parts[0].casefold()
    if first == _SHARE_ALIAS:
        rest = parts[1:]
        if not rest:
            return command if pending else "share"
        if len(rest) <= 2 and parse_reference(" ".join(rest)) is not None:
            return f"share {' '.join(rest)}"
        return command
    if first == "badilisha" and len(parts) > 1:
        return f"edit {' '.join(parts[1:])}"
    for alias_words in (2, 1):
        if len(parts) < alias_words:
            continue
        alias = " ".join(parts[:alias_words]).casefold()
        english = COMMAND_ALIASES.get(alias)
        if english is None:
            continue
        rest = parts[alias_words:]
        if not rest:
            return english
        if len(rest) <= 2 and parse_reference(" ".join(rest)) is not None:
            return f"{english} {' '.join(rest)}"
        if english == "history" and len(rest) == 1 and rest[0].isdigit():
            return f"history {rest[0]}"
    return command


# Plain reasons, used when the cited explanation has nothing a reader can use.
PLAIN_REASONS = {
    "SUPPORTED": "Reliable sources confirm this claim.",
    "CONTRADICTED": "Reliable sources contradict this claim.",
    "PARTLY_TRUE": "Sources support part of this claim, but not all of it.",
    "INSUFFICIENT_EVIDENCE": (
        "I couldn’t find enough reliable sources that address this directly. "
        "That doesn’t mean it is true or false."
    ),
    "NOT_VERIFIABLE": "This is an opinion or a prediction, so it can’t be checked as a fact.",
}
PLAIN_REASONS_SW = {
    "SUPPORTED": "Vyanzo vya kuaminika vinathibitisha dai hili.",
    "CONTRADICTED": "Vyanzo vya kuaminika vinapinga dai hili.",
    "PARTLY_TRUE": "Vyanzo vinaunga mkono sehemu ya dai hili, si yote.",
    "INSUFFICIENT_EVIDENCE": (
        "Sikupata vyanzo vya kuaminika vinavyozungumzia dai hili moja kwa moja. "
        "Hiyo haimaanishi ni kweli wala si kweli."
    ),
    "NOT_VERIFIABLE": "Hili ni maoni au utabiri, kwa hiyo haliwezi kukaguliwa kama ukweli.",
}


def plain_reason(status: str, language: str = "en") -> str:
    table = PLAIN_REASONS_SW if lang_of(language) == "sw" else PLAIN_REASONS
    return table.get(status, "")


# Confidence in words. These describe how much reliable evidence was found, never proof.
CONFIDENCE_PHRASES = {
    "HIGH": "strong evidence",
    "MEDIUM": "moderate evidence",
    "LOW": "limited evidence",
}
CONFIDENCE_PHRASES_SW = {
    "HIGH": "ushahidi mkubwa",
    "MEDIUM": "ushahidi wa wastani",
    "LOW": "ushahidi mdogo",
}

HOW_SURE = {
    "HIGH": "Strong evidence. Several independent sources point the same way.",
    "MEDIUM": (
        "Moderate evidence. Reliable sources point the same way, but only one or two "
        "address this directly."
    ),
    "LOW": "Limited evidence. Little reliable material addresses this directly.",
}
HOW_SURE_SW = {
    "HIGH": "Ushahidi mkubwa. Vyanzo kadhaa huru vinaelekeza upande mmoja.",
    "MEDIUM": (
        "Ushahidi wa wastani. Vyanzo vya kuaminika vinaelekeza upande mmoja, lakini "
        "kimoja au viwili tu vinazungumzia dai hili moja kwa moja."
    ),
    "LOW": (
        "Ushahidi mdogo. Kuna taarifa chache za kuaminika zinazozungumzia dai hili moja kwa moja."
    ),
}

NOT_PROOF = "This shows what public sources say now. It is not proof either way."
NOT_PROOF_SW = (
    "Hii inaonyesha vyanzo vya umma vinasema nini sasa. Si uthibitisho kwa upande wowote."
)
YOU_DECIDE = "A person decides what to do with it."
YOU_DECIDE_SW = "Binadamu anaamua la kufanya."


def not_proof(language: str = "en") -> str:
    return NOT_PROOF_SW if lang_of(language) == "sw" else NOT_PROOF


# Verdicts for which a confidence line would only mislead.
_NO_CONFIDENCE = {"NOT_VERIFIABLE"}

# Button labels are at most 20 characters (Meta). The button IDs never change with the
# language: they double as typed commands.
RESULT_BUTTON_LABELS = ("Sources", "Share", "Check another")
RESULT_BUTTON_LABELS_SW = ("Vyanzo", "Tuma", "Dai jingine")
INTERACTIVE_BODY_LIMIT = 1024


def result_buttons(
    reference: str, *, has_sources: bool = True, language: str = "en"
) -> list[tuple[str, str]]:
    """Button IDs double as typed commands: SOURCES <ref>, SHARE <ref>, NEW."""
    labels = RESULT_BUTTON_LABELS_SW if lang_of(language) == "sw" else RESULT_BUTTON_LABELS
    sources, share, new = labels
    buttons = [(f"SHARE {reference}", share), ("NEW", new)]
    return ([(f"SOURCES {reference}", sources)] if has_sources else []) + buttons


def preview_buttons(token: str, language: str = "en") -> list[tuple[str, str]]:
    """Submit, Edit, Cancel for the preview with this code (labels at most 20 characters)."""
    submit, edit, cancel = (
        ("Anza kukagua", "Badilisha dai", "Ghairi")
        if lang_of(language) == "sw"
        else ("Submit claim", "Edit claim", "Cancel")
    )
    return [(f"SUBMIT {token}", submit), (f"EDIT {token}", edit), (f"CANCEL {token}", cancel)]


def check_as_written_buttons(language: str = "en") -> list[tuple[str, str]]:
    label = "Kagua kama ilivyo" if lang_of(language) == "sw" else "Check as written"
    return [("CHECK AS IS", label)]


def confidence_number(detail: object, confidence: str = "") -> int | None:
    """The 0-100 score from `confidence_detail`, or None if absent, odd or inconsistent.

    Accepts a dict or an object with a `score`. A number that contradicts the word label
    (strong evidence with a low score, or the reverse) is not shown.
    """
    if detail is None:
        return None
    raw = detail.get("score") if isinstance(detail, dict) else getattr(detail, "score", None)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    if raw != raw or not 0 <= raw <= 100:  # NaN or out of range
        return None
    score = round(raw)
    if confidence == "HIGH" and score < 80:
        return None
    if confidence == "LOW" and score >= 80:
        return None
    return score


def _how_sure(item: FindingView, language: str = "en") -> str | None:
    if item.status in _NO_CONFIDENCE:
        return None
    sw = lang_of(language) == "sw"
    line = (HOW_SURE_SW if sw else HOW_SURE).get(item.confidence)
    if not line:
        return None
    score = (
        confidence_number(item.confidence_detail, item.confidence)
        if item.status in {"SUPPORTED", "CONTRADICTED", "PARTLY_TRUE"}
        else None
    )
    if score is not None:
        line += f" (Alama {score} kati ya 100.)" if sw else f" (Score {score} out of 100.)"
    return f"*{'Uhakika' if sw else 'How sure'}:* {line}"


def related_line(related: list[tuple[str, str]], language: str = "en") -> str | None:
    """related: (reference, short title). One line pointing to the person's earlier cases."""
    if not related:
        return None
    items = ", ".join(
        f"{reference} ({clip(title, 50)})" if title else reference
        for reference, title in related[:3]
    )
    if lang_of(language) == "sw":
        return (
            f"*Ukaguzi wako wa awali unaohusiana:* {items}. "
            "Andika *MATOKEO <kumbukumbu>* kufungua mmoja."
        )
    return f"*Related earlier cases:* {items}. Reply *RESULT <ref>* to open one."


# ---- plain outcome text ---------------------------------------------------------------
# outcome.py (owned by the lead) writes English only and stores it in
# ``finding.confidence_detail["outcome"]`` with a stable ``code``. The Kiswahili below is
# keyed by that code. ``{names}`` is filled from the English "why" (see _names_from_why),
# ``{against}`` is the second group in a disagreement. Sentences are kept short.
_OUTCOME_SW: dict[str, tuple[str, str, str]] = {
    "CONFIRMED_OFFICIAL": (
        "Imethibitishwa na chanzo rasmi au cha marejeo",
        "{names} vinaunga dai hili moja kwa moja.",
        "Unaweza kuliamini. Fungua vyanzo usome maneno yake.",
    ),
    "CONFIRMED_BY_SEVERAL": (
        "Imethibitishwa na vyanzo kadhaa huru",
        "{names} vimeripoti hili bila kutegemeana.",
        "Fungua vyanzo usome kabla ya kusambaza.",
    ),
    "REFUTED_OFFICIAL": (
        "Inapingwa na chanzo rasmi au cha marejeo",
        "{names} vinapinga dai hili moja kwa moja.",
        "Usilisambaze kama ukweli. Vyanzo vinaonyesha lililo sahihi.",
    ),
    "REFUTED_BY_SEVERAL": (
        "Inapingwa na vyanzo kadhaa huru",
        "{names} vinapinga dai hili bila kutegemeana.",
        "Fungua vyanzo uone vinasema nini badala yake.",
    ),
    "PARTLY_TRUE": (
        "Kweli kwa sehemu",
        "Vyanzo vya kuaminika vinaunga sehemu ya dai hili, si sehemu nyingine.",
        "Soma kila sehemu pamoja na vyanzo vyake kabla ya kusambaza.",
    ),
    "OPINION": (
        "Hili ni maoni au utabiri",
        "Haliwezi kukaguliwa kama ukweli, kwa sababu hakuna chanzo kinachoweza kulithibitisha "
        "au kulikanusha.",
        "Nitumie jambo mahususi ndani yake, kama nambari, tarehe, au nani alifanya nini.",
    ),
    "SINGLE_CREDIBLE_REPORT": (
        "Limeripotiwa na chanzo kimoja cha kuaminika, bado halijathibitishwa",
        "{names} viliripoti. Sikupata chanzo cha pili huru wala rekodi rasmi.",
        "Lichukulie kama limeripotiwa, si kuthibitishwa. Angalia tena baadaye au tafuta "
        "chanzo asili.",
    ),
    "SINGLE_CREDIBLE_CHALLENGE": (
        "Chanzo kimoja cha kuaminika kinapinga, bado halijathibitishwa",
        "{names} vinapinga. Sikupata chanzo cha pili huru wala rekodi rasmi.",
        "Usilisambaze kama ukweli. Tafuta chanzo cha pili kabla ya kusema si kweli.",
    ),
    "SAME_ORIGIN": (
        "Limeripotiwa na vyombo kadhaa, lakini kutoka chanzo kimoja",
        "{names} vimebeba ripoti ile ile, kwa hiyo vinahesabiwa kama chanzo kimoja. "
        "Halijathibitishwa kwa kujitegemea.",
        "Tafuta taarifa asili au uthibitisho wa pili huru.",
    ),
    "CONFLICTING": (
        "Vyanzo vya kuaminika vinatofautiana",
        "{names} vinaunga dai hili, huku {against} vikilipinga.",
        "Tafuta hati asili au tamko rasmi litakalomaliza mjadala.",
    ),
    "NO_RECOGNISED_SOURCES": (
        "Nimepata kurasa, lakini hakuna kutoka vyanzo ninavyoweza kuvidhamini",
        "Kurasa zinazotaja hili ni za tovuti ambazo sijazithibitisha kuwa za kuaminika. "
        "Kwa hiyo siwezi kuzihesabu.",
        "Tuma kiungo cha chombo cha habari au chanzo rasmi, kama unacho.",
    ),
    "SOURCES_NOT_READ": (
        "Nimepata kurasa lakini sikuweza kuzisoma",
        "Kurasa zinazoweza kujibu hili hazikufunguka kwangu. Kwa hiyo hakuna kilichokaguliwa.",
        "Jaribu tena baada ya dakika chache.",
    ),
    "NO_SOURCES_FOUND": (
        "Sikupata taarifa za kuaminika kuhusu hili",
        "Nilitafuta, sikupata chanzo kinachozungumzia hili moja kwa moja. Hiyo haifanyi liwe "
        "uongo. Linaweza kuwa jipya, la eneo dogo, au limeandikwa tofauti.",
        "Ongeza tarehe, mahali au jina, au tuma ujumbe asili au kiungo.",
    ),
    "NOT_ADDRESSED": (
        "Nimesoma vyanzo, lakini hakuna kinachozungumzia hili moja kwa moja",
        "Kurasa nilizoweza kusoma zilihusu mambo yanayohusiana, si dai hili.",
        "Ongeza tarehe, mahali au jina ili kulibana.",
    ),
}
_NO_NAMES_SW = "Chanzo cha kuaminika"

# English "why" shapes from outcome.py, used to recover the source names for Kiswahili.
_WHY_NAMES = (
    re.compile(
        r"^(?P<names>.+?) (?:directly support it|report it independently of each other"
        r"|directly contradict it|contradict it independently of each other"
        r"|reported it|challenge it|carry the same report)\b"
    ),
)
_WHY_CONFLICT = re.compile(r"^(?P<names>.+?) support it, while (?P<against>.+?) challenge it\.")


def _names_from_why(why: str, fallback: list[str]) -> tuple[str, str]:
    """(names, against-names) read from outcome.py's English sentence, else from `fallback`."""
    conflict = _WHY_CONFLICT.match(why or "")
    if conflict:
        return _swahili_list(conflict["names"]), _swahili_list(conflict["against"])
    for pattern in _WHY_NAMES:
        match = pattern.match(why or "")
        if match and match["names"].lower() != "a credible source":
            return _swahili_list(match["names"]), ""
    if fallback:
        return _swahili_list(", ".join(fallback[:3])), ""
    return _NO_NAMES_SW, ""


def _swahili_list(names: str) -> str:
    return re.sub(r"\band\b", "na", names)


def outcome_text(
    outcome: dict, language: str = "en", *, fallback_names: list[str] | None = None
) -> tuple[str, str, str]:
    """(headline, why, next step) for an outcome dict, in the requested language.

    English is outcome.py's own text. Kiswahili is rendered from the outcome code; an
    unknown code falls back to the English text so nothing is ever dropped.
    """
    headline = str(outcome.get("headline") or "")
    why = str(outcome.get("why") or "")
    next_step = str(outcome.get("next_step") or "")
    if lang_of(language) != "sw":
        return headline, why, next_step
    template = _OUTCOME_SW.get(str(outcome.get("code") or ""))
    if template is None:
        return headline, why, next_step
    names, against = _names_from_why(why, fallback_names or [])
    return (
        template[0],
        template[1].format(names=names, against=against or _NO_NAMES_SW.lower()),
        template[2],
    )


def _outcome(item: FindingView) -> dict | None:
    """The plain explanation stored with a finding, when it is well formed."""
    detail = getattr(item, "confidence_detail", None)
    outcome = detail.get("outcome") if isinstance(detail, dict) else None
    if isinstance(outcome, dict) and outcome.get("headline") and outcome.get("why"):
        return outcome
    return None


def _undecided_label(
    item: FindingView, language: str = "en", names: list[str] | None = None
) -> str:
    """For an undecided result, say why, not just 'not enough evidence'."""
    outcome = _outcome(item)
    if item.status == "INSUFFICIENT_EVIDENCE" and outcome:
        return outcome_text(outcome, language, fallback_names=names)[0]
    return verdict_headline(item.status, language)


# ---- what was not checked --------------------------------------------------------------


def not_checked_line(
    *, unopened: int = 0, search_limited: bool = False, language: str = "en"
) -> str | None:
    """One line on what was left out, or None when nothing known was left out.

    ``unopened``: sources that were found but could not be opened. ``search_limited``:
    the search stopped early or skipped steps, so sources may be missing.
    """
    sw = lang_of(language) == "sw"
    parts: list[str] = []
    if unopened > 0:
        if sw:
            parts.append(
                "Chanzo 1 hakikuweza kufunguliwa."
                if unopened == 1
                else f"Vyanzo {unopened} havikuweza kufunguliwa."
            )
        else:
            parts.append(
                "1 source could not be opened."
                if unopened == 1
                else f"{unopened} sources could not be opened."
            )
    if search_limited:
        parts.append(
            "Baadhi ya hatua za utafutaji zilikuwa na kikomo, kwa hiyo vyanzo vingine "
            "vinaweza kukosekana."
            if sw
            else "Some search steps were limited, so some sources may be missing."
        )
    if not parts:
        return None
    return f"*{'Visivyokaguliwa' if sw else 'Not checked'}:* " + " ".join(parts)


# ---- result ----------------------------------------------------------------------------


def _single_body(
    item: FindingView, language: str, names: list[str], body_limit: int, with_next: bool
) -> tuple[str, str | None]:
    """(paragraph under the claim, optional next-step line) for one finding."""
    sw = lang_of(language) == "sw"
    outcome = _outcome(item)
    if outcome is not None:
        headline, why, next_step = outcome_text(outcome, language, fallback_names=names)
        if item.status == "INSUFFICIENT_EVIDENCE":
            return clip(f"{why} {next_step}", body_limit), None
        # Decided: the cited explanation first (in English only), then what kind of
        # confirmation it is. Kiswahili has no translation of the cited sentences, so it
        # shows the outcome text, which is written in Kiswahili.
        lead = clip(f"{headline}. {why}", body_limit)
        explanation = "" if sw else clip(item.headline, max(0, body_limit - len(lead) - 1))
        if explanation and explanation.casefold() in lead.casefold():
            explanation = ""
        text = f"{lead} {explanation}".strip()
        return text, (clip(next_step, 160) if with_next else None)
    if sw:
        return clip(plain_reason(item.status, language), body_limit), None
    return clip(item.headline, body_limit), None


def result_message(
    findings: list[FindingView],
    *,
    source_names: list[str],
    reference: str,
    stopped_early: bool = False,
    stopped_reason: str | None = None,
    retry_hint: str | None = None,
    related: list[tuple[str, str]] | None = None,
    language: str = "en",
    unopened_sources: int = 0,
    search_limited: bool = False,
) -> str:
    """Verdict, what the sources say, who they are, how sure. Short enough for buttons.

    The verdict leads. Confidence is given in words; a number appears only when the
    finding carries a consistent `confidence_detail`. Nothing here claims proof.

    Order (UX document 4.1): verdict, claim and reason, how sure, what was not checked,
    sources, the not-proof line, the you-decide line, then the next-step hint. When the
    text is too long for a message with buttons, extras go first: related cases, the tap
    hint, the you-decide line, the sources line, the outcome's next step. The verdict,
    how sure, not-checked and not-proof lines are kept.
    """
    sw = lang_of(language) == "sw"
    note = None
    if stopped_early:
        note = (
            "*Ukaguzi huu ulisimama mapema, kwa hiyo chukulia matokeo haya kuwa ya awali.*"
            if sw
            else "*This check stopped early, so treat the result below as preliminary.*"
        )
        if stopped_reason:
            note += f"\n{stopped_reason}"
        if retry_hint:
            note += f"\n{retry_hint}"

    def build(*, claim_limit: int, body_limit: int, drop: int) -> list[str]:
        """Message lines; `drop` removes extras in order (1 related ... 5 next step)."""
        lines: list[str] = [note] if note else []
        if not findings:
            lines.append(
                "Sikuweza kufikia matokeo ya dai hili. Hiyo haimaanishi ni kweli wala si kweli."
                if sw
                else "I couldn’t reach a result for this claim. That doesn’t mean it is true "
                "or false."
            )
        elif len(findings) == 1:
            item = findings[0]
            lines.append(f"*{_undecided_label(item, language, source_names)}*")
            body, next_step = _single_body(item, language, source_names, body_limit, drop < 5)
            lines.append(f"“{clip(item.claim, claim_limit)}”\n{body}")
            if next_step:
                lines.append(next_step)
        else:
            count = len(findings)
            lines.append(f"*Madai {count} yamekaguliwa*" if sw else f"*{count} claims checked*")
            for number, item in enumerate(findings, start=1):
                label = _undecided_label(item, language, source_names)
                words = (CONFIDENCE_PHRASES_SW if sw else CONFIDENCE_PHRASES).get(item.confidence)
                tag = f" ({words})" if words and item.status not in _NO_CONFIDENCE else ""
                reason = plain_reason(item.status, language) if sw else item.headline
                lines.append(
                    f"{number}. *{label}*{tag}\n“{clip(item.claim, min(claim_limit, 110))}”\n"
                    f"{clip(reason, min(body_limit, 150))}"
                )
        details = []
        if len(findings) == 1:
            sure = _how_sure(findings[0], language)
            if sure:
                details.append(sure)
        missing = not_checked_line(
            unopened=unopened_sources, search_limited=search_limited, language=language
        )
        if missing and findings:
            details.append(missing)
        if source_names and drop < 4:
            details.append(f"*{'Vyanzo' if sw else 'Sources'}:* " + ", ".join(source_names[:3]))
        if details:
            lines.append("\n".join(details))
        related_text = related_line(related or [], language)
        if related_text and drop < 1:
            lines.append(related_text)
        if findings:
            lines.append(f"_{not_proof(language)}_")
            if drop < 3:
                lines.append(f"_{YOU_DECIDE_SW if sw else YOU_DECIDE}_")
            if drop < 2:
                if source_names and drop < 4:
                    lines.append(
                        "Bonyeza *Vyanzo* kuona viungo na nukuu, au *Tuma* kusambaza."
                        if sw
                        else "Tap *Sources* for the links and quotes, or *Share* to forward it."
                    )
                else:
                    lines.append(
                        "Bonyeza *Tuma* kusambaza." if sw else "Tap *Share* to forward it."
                    )
        return lines

    def render(lines: list[str]) -> str:
        return fit("\n\n".join(lines), reference, language)

    message = render(build(claim_limit=200, body_limit=360, drop=0))
    if len(message) > INTERACTIVE_BODY_LIMIT and findings:
        for claim_limit, body_limit, drop in (
            (200, 360, 1),
            (200, 360, 2),
            (200, 360, 3),
            (200, 360, 4),
            (200, 360, 5),
            (140, 260, 5),
            (100, 180, 5),
            (70, 120, 5),
        ):
            message = render(build(claim_limit=claim_limit, body_limit=body_limit, drop=drop))
            if len(message) <= INTERACTIVE_BODY_LIMIT:
                break
        else:
            # Last resort: keep the verdict and the not-proof line, cut everything between.
            footer = f"\n\n_{_ref_label(language)}: {reference}_"
            lines = build(claim_limit=60, body_limit=100, drop=5)
            proof = f"_{not_proof(language)}_"
            budget = INTERACTIVE_BODY_LIMIT - len(footer) - len(proof) - 2
            kept = _truncate("\n\n".join(line for line in lines if line != proof), budget)
            message = f"{kept}\n\n{proof}{footer}"
    return message


def sources_message(
    entries: list[tuple[str, str, str]], *, reference: str, language: str = "en"
) -> str:
    """entries: (source name, link, quoted passage)."""
    sw = lang_of(language) == "sw"
    if not entries:
        return fit(
            "Sina viungo vya vyanzo vilivyohifadhiwa kwa ukaguzi huu. Andika *MATOKEO* kuona "
            "matokeo."
            if sw
            else "I don’t have source links saved for this check. "
            "Reply *RESULT* to see the result.",
            reference,
            language,
        )
    lines = ["*Vyanzo vya ukaguzi huu*" if sw else "*Sources for this check*"]
    for number, (name, url, passage) in enumerate(entries, start=1):
        quote = " ".join(passage.split())
        block = f"*{number}. {name}*"
        if quote:
            block += f"\n_“{clip(quote, 220)}”_"
        lines.append(f"{block}\n{url}")
    lines.append(
        "Andika *TUMA* kupata toleo fupi la kusambaza."
        if sw
        else "Reply *SHARE* to get a short version to forward."
    )
    return fit("\n\n".join(lines), reference, language)


_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "sw": ("Jan", "Feb", "Mac", "Apr", "Mei", "Jun", "Jul", "Ago", "Sep", "Okt", "Nov", "Des"),
}


def format_date(moment: datetime | None, language: str = "en") -> str:
    """ "9 Dec 2026" in Nairobi time, with the time zone named."""
    moment = moment or datetime.now(ZoneInfo("Africa/Nairobi"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("UTC"))
    local = moment.astimezone(ZoneInfo("Africa/Nairobi"))
    months = _MONTHS["sw" if lang_of(language) == "sw" else "en"]
    return f"{local.day} {months[local.month - 1]} {local.year} (EAT)"


def share_card(
    findings: list[tuple],
    *,
    source_names: list[str],
    reference: str,
    whatsapp_number: str | None,
    site_url: str | None,
    language: str = "en",
    checked_at: datetime | None = None,
) -> str:
    """A self-contained message made to be forwarded: no commands, no buttons.

    findings: (claim, status, plain reason) or (claim, status, plain reason, outcome dict).
    The card is headed "Agent Zero check", not "fact-check": it reports what sources say on
    a date, and carries the not-proof line so a forward is never read as an official ruling.
    """
    sw = lang_of(language) == "sw"
    lines = ["*Ukaguzi wa Agent Zero*" if sw else "*Agent Zero check*"]
    for entry in findings[:3]:
        claim, status, why = entry[0], entry[1], entry[2]
        outcome = entry[3] if len(entry) > 3 and isinstance(entry[3], dict) else None
        label = verdict_headline(status, language)
        if sw:
            why = (
                outcome_text(outcome, language, fallback_names=source_names)[1]
                if outcome
                else plain_reason(status, language)
            )
        lines.append(
            f"{'Dai' if sw else 'Claim'}: “{clip(claim, 160)}”\n"
            f"{'Matokeo' if sw else 'Result'}: *{label}*. {clip(why, 200)}"
        )
    if source_names:
        lines.append(("Vyanzo: " if sw else "Sources: ") + ", ".join(source_names[:3]))
    lines.append(f"{'Imekaguliwa' if sw else 'Checked'}: {format_date(checked_at, language)}")
    lines.append(not_proof(language))
    invite = []
    if whatsapp_number:
        digits = "".join(ch for ch in whatsapp_number if ch.isdigit())
        invite.append(f"{CLAIM_INVITE_SW if sw else CLAIM_INVITE_EN}: https://wa.me/{digits}")
    if site_url:
        invite.append(f"{'Jifunze zaidi' if sw else 'Learn more'}: {site_url.rstrip('/')}")
    if invite:
        lines.append("\n".join(invite))
    lines.append(f"{_ref_label(language)}: {reference}")
    return _truncate("\n\n".join(lines), MAX_MESSAGE)


CLAIM_INVITE_SW = "Kagua dai mwenyewe kwenye WhatsApp"
CLAIM_INVITE_EN = "Check a claim yourself on WhatsApp"


def no_result_yet(language: str = "en") -> str:
    if lang_of(language) == "sw":
        return "Ukaguzi huo bado hauna matokeo. Andika *HALI* kuona unaendeleaje."
    return "That check doesn’t have a result yet. Reply *STATUS* to see how it’s going."


def media_enabled() -> bool:
    """Whether WhatsApp images and videos are read (WHATSAPP_MEDIA_ENABLED)."""
    from app.core.config import get_settings

    return bool(getattr(get_settings(), "whatsapp_media_enabled", False))


def new_check_prompt(language: str = "en") -> str:
    """Says what is supported. Images are mentioned only when WHATSAPP_MEDIA_ENABLED is on."""
    if media_enabled():
        if lang_of(language) == "sw":
            return (
                "Nitumie dai, kiungo, picha au video unayotaka nikague. Siwezi kusikiliza "
                "ujumbe wa sauti bado."
            )
        return (
            "Send me the next claim, link, photo or video you want checked. I can’t listen "
            "to voice notes yet."
        )
    if lang_of(language) == "sw":
        return (
            "Nitumie dai au kiungo kingine unachotaka nikague. Ninasoma maandishi na viungo, "
            "si picha bado."
        )
    return (
        "Send me the next claim or link you want checked. I read typed text and links, "
        "not images yet."
    )


# ---- notices used in the preview and in the started message ------------------------------


def notification_notice(kind: str, language: str = "en") -> str:
    """kind: "off" (opted out), "on" (will message), "none" (no outbound support path)."""
    sw = lang_of(language) == "sw"
    if kind == "off":
        return (
            "Ujumbe wa kiotomatiki umezimwa, kwa hiyo andika *MATOKEO* baadaye uone matokeo."
            if sw
            else "Automatic messages are off, so reply *RESULT* later to see it."
        )
    if kind == "on":
        return (
            "Nitakutumia matokeo hapa. Andika *SIMAMISHA* kama hutaki ujumbe wa kiotomatiki."
            if sw
            else "I’ll message you here with the result. Reply *STOP* if you’d rather not "
            "get automatic messages."
        )
    return (
        "Andika *MATOKEO* dakika chache baada ya kutuma uone matokeo."
        if sw
        else "Reply *RESULT* a few minutes after submitting to see it."
    )


def update_expectation(kind: str, language: str = "en") -> str:
    sw = lang_of(language) == "sw"
    if kind == "off":
        return (
            "Ujumbe wa kiotomatiki umezimwa. Andika *MATOKEO* ukitaka kuona matokeo."
            if sw
            else "Automatic messages are off. Reply *RESULT* when you want to see it."
        )
    if kind == "none":
        return (
            "Andika *MATOKEO* baada ya dakika chache uone matokeo, au *HALI* kuona maendeleo."
            if sw
            else "Reply *RESULT* in a few minutes to see it, or *STATUS* for progress."
        )
    return (
        "Nitakutumia ujumbe hapa matokeo yakiwa tayari. Usiposikia kutoka kwangu, andika *MATOKEO*."
        if sw
        else "I’ll message you here when it’s ready. If you don’t hear from me, reply *RESULT*."
    )


def preview_message(claims: list[str], *, notification_notice: str, language: str = "en") -> str:
    """Restate the claim in one short line so the person can correct it before any work."""
    plural = len(claims) > 1
    claim_lines = "\n".join(f"• {clip(text, 300)}" for text in claims)
    if lang_of(language) == "sw":
        heading = "Nimeelewa madai haya:" if plural else "Nimeelewa dai hili:"
        return (
            f"{heading}\n\n{claim_lines}\n\n"
            "Je, ni sahihi? Kama sivyo, bonyeza *Badilisha dai* kisha uniambie nini cha "
            "kubadilisha.\n"
            "Nitatafuta vyanzo vya umma na kukuambia wazi nilichopata, pamoja na nisichoweza "
            "kuthibitisha.\n"
            f"{notification_notice}\n\n"
            "*Bado sijaanza.* Bonyeza kitufe, au andika *NDIYO* kuanza, *BADILISHA* "
            "kubadilisha, au *GHAIRI*."
        )
    heading = "Here are the claims I understood:" if plural else "Here’s the claim I understood:"
    return (
        f"{heading}\n\n{claim_lines}\n\n"
        "Is that right? If not, tap *Edit claim* and tell me what to change.\n"
        "I’ll search public sources and tell you plainly what I find, including what I "
        "couldn’t confirm.\n"
        f"{notification_notice}\n\n"
        "*Nothing has started yet.* Tap a button below, or reply *YES* to start, "
        "*EDIT* to change it, or *CANCEL*."
    )


def registered_message(reference: str, update_expectation_text: str, language: str = "en") -> str:
    if lang_of(language) == "sw":
        return (
            "*Sawa. Naanza kukagua sasa.*\n\n"
            "Kwa kawaida huchukua dakika chache.\n"
            f"{update_expectation_text}\n\n"
            f"_Kumbukumbu: {reference}_"
        )
    return (
        "*Got it. I’m checking this now.*\n\n"
        "It usually takes a few minutes.\n"
        f"{update_expectation_text}\n\n"
        f"_Ref: {reference}_"
    )


def status_message(
    stage: str | None,
    status_value: str,
    reference: str,
    *,
    queued_retry: bool,
    retry_hint: str | None = None,
    language: str = "en",
) -> str:
    sw = lang_of(language) == "sw"
    if queued_retry:
        return fit(
            "*Jaribio lako la pili linasubiri zamu.* Huhitaji kutuma dai tena."
            if sw
            else "*Your retry is waiting in line.* No need to send the claim again.",
            reference,
            language,
        )
    if status_value == "COMPLETE":
        body = (
            "*Imekamilika.* Andika *MATOKEO* kuona nilichopata."
            if sw
            else "*Done.* Reply *RESULT* to see what I found."
        )
    elif status_value == "CANCELLED":
        body = (
            "*Ukaguzi huu umeghairiwa.* Nitumie dai jipya wakati wowote."
            if sw
            else "*This check was cancelled.* Send a new claim whenever you’re ready."
        )
    elif status_value == "FAILED":
        body = (
            "*Ukaguzi huu haukuweza kukamilika.* Hakuna hitimisho.\n"
            "Andika *MATOKEO* kuona kilichokusanywa kabla haujasimama."
            if sw
            else "*This check couldn’t be completed.* No conclusion is available.\n"
            "Reply *RESULT* to see anything gathered before it stopped."
        )
    elif status_value == "NEEDS_REVIEW":
        body = (
            "*Ukaguzi huu ulisimama kabla ya kukamilika.* Hakuna hitimisho la mwisho bado.\n"
            "Andika *MATOKEO* kuona kilichokusanywa kabla haujasimama."
            if sw
            else "*This check stopped before it finished.* No final conclusion yet.\n"
            "Reply *RESULT* to see anything gathered before it stopped."
        )
    else:
        labels = PROGRESS_LABELS_SW if sw else PROGRESS_LABELS
        label = labels.get(stage or status_value, "Bado inafanya kazi" if sw else "Still working")
        body = f"*{label}...*\n" + (
            "Nitakutumia ujumbe matokeo yakiwa tayari, au andika *MATOKEO* kuangalia."
            if sw
            else "I’ll message you when the result is ready, or reply *RESULT* to check."
        )
    if retry_hint:
        body += f"\n{retry_hint}"
    return fit(body, reference, language)


def history_message(rows: list[tuple[str, str, str]], *, page: int, language: str = "en") -> str:
    """rows: (reference, plain status label, claim snippet)."""
    sw = lang_of(language) == "sw"
    lines = [
        f"*Ukaguzi wako* (ukurasa {page}, mpya kwanza)"
        if sw
        else f"*Your checks* (page {page}, newest first)"
    ]
    for reference, label, claim in rows:
        suffix = f"\n   {clip(claim, 90)}" if claim else ""
        lines.append(f"• {reference} · {label}{suffix}")
    lines.append(
        f"Andika *MATOKEO <kumbukumbu>* kufungua mmoja, au *HISTORIA {page + 1}* kuona wa zamani."
        if sw
        else f"Reply *RESULT <reference>* to open one, or *HISTORY {page + 1}* for older checks."
    )
    return "\n".join(lines)


_STATUS_LABELS = {
    "RECEIVED": ("waiting", "inasubiri"),
    "PROCESSING": ("in progress", "inaendelea"),
    "ANALYZING": ("in progress", "inaendelea"),
    "RESEARCHING": ("in progress", "inaendelea"),
    "CORROBORATING": ("in progress", "inaendelea"),
    "GENERATING_BRIEF": ("almost done", "inakaribia kuisha"),
    "COMPLETE": ("done", "imekamilika"),
    "NEEDS_REVIEW": ("stopped early", "imesimama mapema"),
    "FAILED": ("couldn’t finish", "haikukamilika"),
    "CANCELLED": ("cancelled", "imeghairiwa"),
}


def case_status_label(status_value: str, language: str = "en") -> str:
    labels = _STATUS_LABELS.get(status_value, ("in progress", "inaendelea"))
    return labels[1] if lang_of(language) == "sw" else labels[0]


def help_message(language: str = "en") -> str:
    text = _help_message(language)
    if not media_enabled():
        return text
    if lang_of(language) == "sw":
        return text.replace(
            "Ninasoma maandishi na viungo. Siwezi kusoma picha, ujumbe wa sauti wala video "
            "bado.",
            "Ninasoma maandishi, viungo, picha na video. Siwezi kusikiliza ujumbe wa sauti "
            "bado.",
        )
    return text.replace(
        "I read typed text and links. I can’t read images, voice notes or videos yet.",
        "I read typed text, links, photos and videos. I can’t listen to voice notes yet.",
    )


def _help_message(language: str = "en") -> str:
    if lang_of(language) == "sw":
        return (
            "*Mimi ni Agent Zero.* Ninakagua madai kwa kutumia vyanzo vya umma.\n\n"
            "*Jaribu hivi:*\n"
            "• Bandika dai au kiungo unachotaka nikague, kwa Kiingereza, Kiswahili au Sheng\n"
            "• Au uliza swali tu\n\n"
            "Ninasoma maandishi na viungo. Siwezi kusoma picha, ujumbe wa sauti wala video "
            "bado.\n\n"
            "Nitakuonyesha nilichoelewa *kabla* ya kuanza, ili uwe na udhibiti.\n\n"
            "*Amri fupi*\n"
            "• *MATOKEO*: matokeo yako ya mwisho\n"
            "• *VYANZO*: viungo na nukuu nyuma yake\n"
            "• *TUMA*: toleo fupi la kusambaza kwenye kikundi\n"
            "• *HISTORIA*: ukaguzi wako wa hivi karibuni\n"
            "• *HALI*: ukaguzi unaendeleaje\n"
            "• *SIMAMISHA*: zima ujumbe wa matokeo wa kiotomatiki\n\n"
            "_English: HELP, RESULT, SOURCES, SHARE, HISTORY, STATUS, STOP_"
        )
    return (
        "*I’m Agent Zero.* I check claims against public sources.\n\n"
        "*Try this:*\n"
        "• Paste a claim or a link you want checked, in English, Kiswahili or Sheng\n"
        "• Or just ask a question\n\n"
        "I read typed text and links. I can’t read images, voice notes or videos yet.\n\n"
        "I’ll show you what I understood *before* I start, so you stay in control.\n\n"
        "*Shortcuts*\n"
        "• *RESULT*: your latest result\n"
        "• *SOURCES*: the links and quotes behind it\n"
        "• *SHARE*: a short version to forward to a group\n"
        "• *HISTORY*: your recent checks\n"
        "• *STATUS*: how a check is going\n"
        "• *STOP*: turn off automatic result messages\n\n"
        "_Kiswahili: MSAADA, MATOKEO, HALI, HISTORIA, GHAIRI_"
    )


def login_code_message(code: str, minutes: int, language: str = "en") -> str:
    if lang_of(language) == "sw":
        return (
            f"*{code}* ni msimbo wako wa kuingia Agent Zero.\n\n"
            f"Uandike kwenye tovuti ya Agent Zero ndani ya dakika {minutes}. Unatumika mara moja.\n"
            "Usimpe mtu msimbo huu. Agent Zero haitakuomba kamwe kwenye mazungumzo."
        )
    return (
        f"*{code}* is your Agent Zero login code.\n\n"
        f"Enter it on the Agent Zero website within {minutes} minutes. It works once.\n"
        "Never share this code. Agent Zero will never ask you for it in a chat."
    )


LOGIN_CODE_SAVED_NOTE = "A login code was sent. It is not stored here."

LOGIN_TOO_MANY_CODES = (
    "You've asked for several login codes already. Use the latest one, "
    "or wait a few minutes and send *LOGIN* again."
)
LOGIN_TOO_MANY_CODES_SW = (
    "Umeomba msimbo wa kuingia mara kadhaa tayari. Tumia wa mwisho, au subiri dakika "
    "chache kisha uandike *INGIA* tena."
)

LOGIN_UNAVAILABLE = "Sign-in isn't available right now. Please try again later."
LOGIN_UNAVAILABLE_SW = "Kuingia hakupatikani sasa hivi. Tafadhali jaribu tena baadaye."


def login_too_many_codes(language: str = "en") -> str:
    return LOGIN_TOO_MANY_CODES_SW if lang_of(language) == "sw" else LOGIN_TOO_MANY_CODES


def login_unavailable(language: str = "en") -> str:
    return LOGIN_UNAVAILABLE_SW if lang_of(language) == "sw" else LOGIN_UNAVAILABLE


def no_check_found(language: str = "en") -> str:
    if lang_of(language) == "sw":
        return "Sijapata ukaguzi wa namba hii bado.\nNitumie dai au kiungo nami nitaangalia."
    return (
        "I couldn’t find a check for this number yet.\n"
        "Send me a claim or a link and I’ll look into it."
    )


def failed_without_summary(
    *, claims: list[str], reason: str, sources: str, retry_line: str, language: str = "en"
) -> str:
    sw = lang_of(language) == "sw"
    parts = [
        "*Ukaguzi huu umesimama kabla ya kukamilika.* Hakuna hitimisho."
        if sw
        else "*This check stopped before it finished.* No conclusion is available."
    ]
    if claims:
        parts.append(
            ("*Dai:*\n" if sw else "*Claim:*\n")
            + "\n".join(f"• {clip(text, 240)}" for text in claims)
        )
    parts.append(reason)
    if sources:
        parts.append(
            (
                "*Kurasa nilizopata kabla haujasimama* (bado hazijathibitishwa kuwa ushahidi):\n"
                if sw
                else "*Pages I found before it stopped* (not confirmed as evidence yet):\n"
            )
            + sources
        )
    parts.append(retry_line)
    return "\n\n".join(parts)


def failure_reason(code: str | None, language: str = "en") -> str:
    if lang_of(language) == "sw":
        return FAILURE_REASONS_SW.get(code or "", DEFAULT_FAILURE_REASON_SW)
    return FAILURE_REASONS.get(code or "", DEFAULT_FAILURE_REASON)


# ---- limits ----------------------------------------------------------------------------


def chat_limit_message(reset_label: str | None, language: str = "en") -> str:
    """The chat budget is used up (rate limit). Says when to come back and that nothing started."""
    if lang_of(language) == "sw":
        if reset_label:
            return (
                "Nimefikia kikomo cha mazungumzo kwa sasa. Nimepata ujumbe wako, lakini "
                f"sijaanza kitu. Nitarudi {reset_label}. Tuma dai lako tena wakati huo."
            )
        return (
            "Nimefikia kikomo cha mazungumzo kwa sasa. Nimepata ujumbe wako, lakini sijaanza "
            "kitu. Tafadhali jaribu tena baadaye."
        )
    if reset_label:
        return (
            "I’ve hit my chat limit for now. I’ll be back at "
            f"{reset_label}. I got your message, but nothing was started. "
            "Please send your claim again then."
        )
    return (
        "I’ve hit my chat limit for now. I got your message, but nothing was started. "
        "Please try again later."
    )


def daily_limit_message(limit: int, reset_label: str | None, language: str = "en") -> str:
    """The person's daily number of checks is used up. States the number and the reset time."""
    if lang_of(language) == "sw":
        when = f" Unaweza kutuma tena baada ya {reset_label}." if reset_label else ""
        return (
            f"Umefikia kikomo cha leo cha ukaguzi {limit}. Kikomo hiki kinawapa wote nafasi."
            f"{when} Ukaguzi unaoendelea utakamilika."
        )
    when = (
        f" You can send more after {reset_label}." if reset_label else " Please try again tomorrow."
    )
    return (
        f"You have reached today’s limit of {limit} checks. The limit gives everyone a turn."
        f"{when} Checks already running will still finish."
    )


def trouble_message(language: str = "en") -> str:
    if lang_of(language) == "sw":
        return (
            "Samahani, nina tatizo sasa hivi na sikuweza kujibu. Sijaanza kitu. "
            "Tafadhali jaribu tena baada ya dakika chache."
        )
    return (
        "Sorry, I’m having trouble right now and couldn’t answer. Nothing was started. "
        "Please try again in a few minutes."
    )


def election_note(language: str = "en") -> str:
    """Said when someone asks about unofficial tallies: only the IEBC declares a result."""
    if lang_of(language) == "sw":
        return (
            "Kumbuka: matokeo ya uchaguzi ni ya mwisho tu IEBC inapoyatangaza. "
            "Hesabu zinazosambazwa kabla ya hapo si rasmi."
        )
    return (
        "Note: election results are only final when the IEBC declares them. "
        "Tallies shared before then are unofficial."
    )


# ---- fixed replies keyed by name ---------------------------------------------------------
# Short replies used by commands, handler, drafts and case_replies. English is the original
# wording, except where a UX gap required a change (a next action, no screenshot invitation).
_TEXT: dict[str, tuple[str, str]] = {
    "too_long": (
        "That message is too long for me. Please send the key part, under {limit} characters.",
        "Ujumbe huo ni mrefu mno kwangu. Tafadhali tuma sehemu kuu, chini ya herufi {limit}.",
    ),
    "preview_expired_confirm": (
        "That preview expired, so I didn't start an investigation. "
        "Please send the claim again and I'll prepare a fresh preview.",
        "Hakiki hiyo iliisha muda, kwa hiyo sikuanza ukaguzi. Tafadhali tuma dai tena nami "
        "nitaandaa hakiki mpya.",
    ),
    "preview_expired": (
        "That preview has expired. Send the claim again and I’ll prepare a fresh one.",
        "Hakiki hiyo imeisha muda. Tuma dai tena nami nitaandaa mpya.",
    ),
    "tap_submit": (
        "Tap *Submit claim* below to start, or reply *YES*. Nothing has started yet.",
        "Bonyeza *Anza kukagua* hapa chini kuanza, au andika *NDIYO*. Bado sijaanza.",
    ),
    "to_start": (
        "To start, tap *Submit claim* or reply *YES*. Nothing has started yet.",
        "Kuanza, bonyeza *Anza kukagua* au andika *NDIYO*. Bado sijaanza.",
    ),
    "nothing_to_submit_first": (
        "There’s nothing to submit yet. Send me the claim you want checked first.",
        "Hakuna cha kutuma bado. Nitumie kwanza dai unalotaka nikague.",
    ),
    "nothing_to_submit": (
        "There’s nothing to submit yet. Tell me the claim you want checked and I’ll "
        "show you what I understood first. Nothing has started.",
        "Hakuna cha kutuma bado. Niambie dai unalotaka nikague, nami nitakuonyesha "
        "nilichoelewa kwanza. Sijaanza kitu.",
    ),
    "already_underway": (
        "*This check is already underway.* Reply *STATUS* to see how it’s going.",
        "*Ukaguzi huu tayari unaendelea.* Andika *HALI* kuona unaendeleaje.",
    ),
    "cancelled": (
        "Cancelled. Nothing was started. Send another claim whenever you’re ready.",
        "Imeghairiwa. Sijaanza kitu. Nitumie dai lingine ukiwa tayari.",
    ),
    "nothing_to_cancel": (
        "There’s nothing waiting to cancel, and your existing checks are untouched. "
        "Send a claim whenever you’re ready.",
        "Hakuna kitu cha kughairi, na ukaguzi wako uliopo haujaguswa. Nitumie dai ukiwa tayari.",
    ),
    "stale_submit_pending": (
        "That button is from an older preview, so I ignored it. Nothing has started. "
        "Use the latest preview, or reply *YES* to start it.",
        "Kitufe hicho ni cha hakiki ya zamani, kwa hiyo nimekipuuza. Sijaanza kitu. "
        "Tumia hakiki ya mwisho, au andika *NDIYO* kuianza.",
    ),
    "stale_submit_idle": (
        "That button is from an older preview, or one you already used, so I "
        "ignored it. If you submitted that claim, reply *STATUS* to see how it's "
        "going. Otherwise, send the claim again and I'll prepare a fresh preview.",
        "Kitufe hicho ni cha hakiki ya zamani au ulishakitumia, kwa hiyo nimekipuuza. "
        "Kama ulituma dai hilo, andika *HALI* kuona linavyoendelea. Vinginevyo, tuma dai "
        "tena nami nitaandaa hakiki mpya.",
    ),
    "stale_cancel": (
        "That button is from an older preview, so I ignored it. "
        "Use the latest preview, or reply *CANCEL* to start over.",
        "Kitufe hicho ni cha hakiki ya zamani, kwa hiyo nimekipuuza. "
        "Tumia hakiki ya mwisho, au andika *GHAIRI* kuanza upya.",
    ),
    "stale_edit": (
        "That button is from an older preview, so I ignored it. "
        "Use the latest preview, or reply *EDIT* followed by your correction.",
        "Kitufe hicho ni cha hakiki ya zamani, kwa hiyo nimekipuuza. "
        "Tumia hakiki ya mwisho, au andika *BADILISHA* ikifuatiwa na marekebisho yako.",
    ),
    "edit_prompt": (
        "Send the corrected claim in your next message and I’ll show you a new "
        "preview before anything starts. Reply *CANCEL* to stop.",
        "Tuma dai lililosahihishwa kwenye ujumbe unaofuata, nami nitakuonyesha hakiki mpya "
        "kabla ya kuanza. Andika *GHAIRI* kusimamisha.",
    ),
    "stop_done": (
        "*Automatic result messages are off.* Your checks will still run. "
        "Reply *ALERTS ON* to turn them back on.",
        "*Ujumbe wa matokeo wa kiotomatiki umezimwa.* Ukaguzi wako utaendelea. "
        "Andika *WASHA ARIFA* kuwasha tena.",
    ),
    "alerts_on": (
        "*Automatic result messages are on.* I’ll send each result here when it’s "
        "ready, as long as you’ve messaged me in the last 24 hours. Reply *STOP* any time.",
        "*Ujumbe wa matokeo wa kiotomatiki umewashwa.* Nitatuma kila matokeo hapa yakiwa "
        "tayari, mradi umenitumia ujumbe ndani ya saa 24. Andika *SIMAMISHA* wakati wowote.",
    ),
    "alerts_on_unavailable": (
        "I’ve saved your choice, but automatic result messages aren’t available yet. "
        "Reply *RESULT* any time to see your latest result.",
        "Nimehifadhi chaguo lako, lakini ujumbe wa kiotomatiki bado haupatikani. "
        "Andika *MATOKEO* wakati wowote kuona matokeo yako ya mwisho.",
    ),
    "retry_usage": (
        "To retry, reply *RETRY* or *RETRY* followed by the reference.",
        "Kujaribu tena, andika *JARIBU TENA* au *RETRY* ikifuatiwa na kumbukumbu.",
    ),
    "result_usage": (
        "To see a result, reply *RESULT* or *RESULT* followed by the reference.",
        "Kuona matokeo, andika *MATOKEO* au *MATOKEO* ikifuatiwa na kumbukumbu.",
    ),
    "status_usage": (
        "To check progress, reply *STATUS* or *STATUS* followed by the reference.",
        "Kuona maendeleo, andika *HALI* au *HALI* ikifuatiwa na kumbukumbu.",
    ),
    "history_usage": (
        "Reply *HISTORY* for your latest checks, or *HISTORY 2* for older ones.",
        "Andika *HISTORIA* kuona ukaguzi wako wa hivi karibuni, au *HISTORIA 2* kuona wa zamani.",
    ),
    "no_older": (
        "There are no older checks. Reply *HISTORY* to see your newest ones.",
        "Hakuna ukaguzi wa zamani zaidi. Andika *HISTORIA* kuona wa hivi karibuni.",
    ),
    "no_checks_yet": (
        "You haven’t asked me to check anything yet. Send me a claim or a link to start.",
        "Bado hujaniomba nikague kitu. Nitumie dai au kiungo kuanza.",
    ),
    "conversation_empty": (
        "I’m here. Send me a claim or a link and I’ll check it.",
        "Niko hapa. Nitumie dai au kiungo nami nitakikagua.",
    ),
    "factual_pending": (
        "Your claim preview is still waiting. Reply *YES* to start it, or *CANCEL*.",
        "Hakiki ya dai lako bado inasubiri. Andika *NDIYO* kuianza, au *GHAIRI*.",
    ),
    "need_detail": (
        "To check this I need one more detail: who or what exactly is it about, and when? "
        "A name, a place or a link is enough.",
        "Kukagua hili ninahitaji undani mmoja zaidi: ni kuhusu nani au nini hasa, na lini? "
        "Jina, mahali au kiungo vinatosha.",
    ),
    "clarify_footer": (
        "Nothing has started yet. Reply with the detail, or *CANCEL*.",
        "Sijaanza kitu bado. Jibu kwa undani huo, au andika *GHAIRI*.",
    ),
    "need_detail_footer": (
        "Nothing has started yet. Reply with the detail, or *CANCEL*.",
        "Sijaanza kitu bado. Jibu kwa undani huo, au andika *GHAIRI*.",
    ),
    "invalid_link": (
        "That link doesn’t look valid. Send a public http or https URL or "
        "describe the claim in your own words.",
        "Kiungo hicho hakionekani sahihi. Tuma kiungo cha umma cha http au https, au "
        "eleza dai kwa maneno yako.",
    ),
    "no_fact": (
        "I couldn’t find a fact I can check in that. Opinions and predictions "
        "can’t be fact-checked. If there’s a specific fact in it, like a number, "
        "a date, or who said or did what, send just that part. Or paste the "
        "exact message you received.",
        "Sikupata ukweli ninaoweza kukagua kwenye hilo. Maoni na utabiri haviwezi kukaguliwa "
        "kama ukweli. Kama kuna jambo mahususi ndani yake, kama nambari, tarehe, au nani "
        "alifanya nini, nitumie sehemu hiyo tu. Au bandika ujumbe halisi ulioupokea.",
    ),
    "still_cant_pin": (
        "I still can’t pin down one exact claim from this.",
        "Bado siwezi kupata dai moja kamili kutoka kwenye hili.",
    ),
    "check_as_written_offer": (
        "If it’s easier, tap *Check as written* and I’ll check your message exactly as you "
        "wrote it. Or reply *CANCEL*. Nothing has started yet.",
        "Kama ni rahisi, bonyeza *Kagua kama ilivyo* nami nitakagua ujumbe wako kama "
        "ulivyoandika. Au andika *GHAIRI*. Sijaanza kitu bado.",
    ),
    "claim_ready": (
        "Your claim is ready to check:\n\n{claims}\n\n"
        "Reply *YES* to start, *EDIT* to change it, or *CANCEL*.",
        "Dai lako liko tayari kukaguliwa:\n\n{claims}\n\n"
        "Andika *NDIYO* kuanza, *BADILISHA* kubadilisha, au *GHAIRI*.",
    ),
    "what_to_check": (
        "What would you like me to check? Send the claim, a link, or the message you "
        "received, and I’ll take it from there.",
        "Ungependa nikague nini? Tuma dai, kiungo, au ujumbe uliopokea, nami nitaendelea.",
    ),
    "media_ask_image": (
        "What does this image claim? Type it in a sentence, or reply CHECK and I will read "
        "the text in it.",
        "Picha hii inadai nini? Andika dai kwa sentensi moja, au andika ANGALIA nami nitasoma "
        "maandishi yaliyomo.",
    ),
    "media_ask_video": (
        "What does this video claim? Type it in a sentence, or reply CHECK and I will look "
        "at what is shown in it.",
        "Video hii inadai nini? Andika dai kwa sentensi moja, au andika ANGALIA nami nitaangalia "
        "kinachoonyeshwa.",
    ),
    "media_unreadable": (
        "I couldn’t read that file. Please send a clear photo or a short video (JPEG, PNG, "
        "WebP, MP4 or WebM), or type the claim.",
        "Sikuweza kusoma faili hiyo. Tafadhali tuma picha safi au video fupi (JPEG, PNG, WebP, "
        "MP4 au WebM), au andika dai.",
    ),
    "media_too_large": (
        "That file is too large for me. Send a smaller photo or a shorter video, or type the "
        "claim.",
        "Faili hiyo ni kubwa mno. Tuma picha ndogo zaidi au video fupi, au andika dai.",
    ),
    "media_download_failed": (
        "I couldn’t download that file from WhatsApp. Please send it again, or type the claim.",
        "Sikuweza kupakua faili hiyo kutoka WhatsApp. Tafadhali itume tena, au andika dai.",
    ),
    "media_expired": (
        "That photo or video is no longer waiting. Please send it again, or type the claim.",
        "Picha au video hiyo haisubiri tena. Tafadhali itume tena, au andika dai.",
    ),
    "media_voice": (
        "I can’t listen to voice notes yet. Type what was said.",
        "Siwezi kusikiliza ujumbe wa sauti bado. Andika kilichosemwa.",
    ),
    "media_document": (
        "I can only read documents that are photos or videos. Send it as a photo, or type "
        "the claim.",
        "Ninaweza kusoma hati ambazo ni picha au video tu. Itume kama picha, au andika dai.",
    ),
    "need_the_claim": (
        "Send me the message or link you want checked, and I’ll check it.",
        "Nitumie ujumbe au kiungo unachotaka nikague, nami nitakikagua.",
    ),
    "reply_needs_edit": (
        "I couldn’t use that. Send the claim again in your own words and I’ll show you a "
        "preview before anything starts.",
        "Sikuweza kutumia hilo. Tuma dai tena kwa maneno yako, nami nitakuonyesha hakiki "
        "kabla ya kuanza.",
    ),
    "quick_no_source": (
        "I couldn’t find a source for a reliable quick answer, so I won’t guess. "
        "Reply *CHECK* and I’ll run a full check instead.",
        "Sikupata chanzo cha jibu la haraka linaloaminika, kwa hiyo sitakisia. "
        "Andika *KAGUA* nami nitafanya ukaguzi kamili.",
    ),
    "quick_no_fit": (
        "I couldn’t fit a source into a reliable quick answer, so I won’t guess. "
        "Reply *CHECK* and I’ll run a full check instead.",
        "Sikuweza kuweka chanzo kwenye jibu la haraka linaloaminika, kwa hiyo sitakisia. "
        "Andika *KAGUA* nami nitafanya ukaguzi kamili.",
    ),
    "quick_header": (
        "Quick answer from a fresh web search (not a full investigation):\n\n",
        "Jibu la haraka kutoka utafutaji mpya wa mtandaoni (si ukaguzi kamili):\n\n",
    ),
    "quick_sources": ("\n\nSources:\n", "\n\nVyanzo:\n"),
    "quick_footer": (
        "\n\nReply *CHECK* for a full check that compares sources.",
        "\n\nAndika *KAGUA* kwa ukaguzi kamili unaolinganisha vyanzo.",
    ),
    "retry_no_ref": (
        "To avoid retrying the wrong check, send RETRY followed by its case reference.",
        "Ili nisijaribu tena ukaguzi usio sahihi, andika *RETRY* ikifuatiwa na kumbukumbu yake.",
    ),
    "retry_not_fixable": (
        "This kind of problem can’t be fixed by trying again. "
        "Send the claim again as a new check, or contact support.",
        "Tatizo la aina hii haliwezi kutatuliwa kwa kujaribu tena. "
        "Tuma dai tena kama ukaguzi mpya, au wasiliana na msaada.",
    ),
    "retry_not_retryable": (
        "This check can’t be retried from here. Please send the claim again as a "
        "new check, or contact support.",
        "Ukaguzi huu hauwezi kujaribiwa tena kutoka hapa. Tafadhali tuma dai tena kama "
        "ukaguzi mpya, au wasiliana na msaada.",
    ),
    "retry_job_missing": (
        "I couldn’t find a saved run to retry. Please send the claim again.",
        "Sikupata ukaguzi uliohifadhiwa wa kujaribu tena. Tafadhali tuma dai tena.",
    ),
    "retry_already_running": (
        "A retry is already on its way. Reply *STATUS* to see how it’s going.",
        "Jaribio la pili tayari linaendelea. Andika *HALI* kuona linavyoendelea.",
    ),
    "retry_budget": (
        "This check has used up its allowance, so it can’t be retried right now. "
        "Send the claim again as a new check later.",
        "Ukaguzi huu umetumia posho yake, kwa hiyo hauwezi kujaribiwa tena sasa. "
        "Tuma dai tena kama ukaguzi mpya baadaye.",
    ),
    "retry_started": (
        "*I’m trying again with your saved claim.* No need to resend it.\n"
        "Reply *STATUS* to see how it’s going.",
        "*Ninajaribu tena kwa dai lako lililohifadhiwa.* Huhitaji kulituma tena.\n"
        "Andika *HALI* kuona linavyoendelea.",
    ),
    "retry_hint": (
        "Reply *RETRY {ref}* to try again.",
        "Andika *RETRY {ref}* kujaribu tena.",
    ),
    "retry_line": (
        "To try again without resending the claim, reply *RETRY {ref}*.",
        "Kujaribu tena bila kutuma dai upya, andika *RETRY {ref}*.",
    ),
    "retry_unavailable_line": (
        "A retry isn’t available right now. Send the claim again as a new check.",
        "Kujaribu tena hakupatikani sasa. Tuma dai tena kama ukaguzi mpya.",
    ),
    "retry_unavailable_hint": (
        "A retry isn’t available right now. Send the claim again as a new check.",
        "Kujaribu tena hakupatikani sasa. Tuma dai tena kama ukaguzi mpya.",
    ),
    "cancelled_case": (
        "*This check was cancelled.* Send a new claim whenever you’re ready.",
        "*Ukaguzi huu umeghairiwa.* Nitumie dai jipya wakati wowote.",
    ),
    "no_summary": (
        "*This check finished without a saved summary.* No conclusion is "
        "available. Please send the claim again as a new check.",
        "*Ukaguzi huu uliisha bila muhtasari uliohifadhiwa.* Hakuna hitimisho. "
        "Tafadhali tuma dai tena kama ukaguzi mpya.",
    ),
    "fallback_not_checkable": (
        "That’s an opinion or a prediction, so I can’t check it as a fact. If there’s a "
        "specific fact in it, like a number, a date or who did what, send just that part.",
        "Hilo ni maoni au utabiri, kwa hiyo siwezi kulikagua kama ukweli. Kama kuna jambo "
        "mahususi ndani yake, kama nambari, tarehe au nani alifanya nini, nitumie sehemu hiyo tu.",
    ),
    "fallback_open_question": (
        "I can’t answer open questions right now. If you have a claim, a link or a "
        "forwarded message to check, send it and I’ll show you a preview.",
        "Siwezi kujibu maswali ya wazi sasa hivi. Kama una dai, kiungo au ujumbe uliosambazwa "
        "wa kukagua, nitumie nami nitakuonyesha hakiki.",
    ),
    "repeat_prefix": (
        "Nothing has changed since my last message.",
        "Hakuna kilichobadilika tangu ujumbe wangu wa mwisho.",
    ),
    "unsupported_in_pending": (
        "I can’t read that yet. Type the claim or paste a link and I’ll go on from there.",
        "Siwezi kusoma hilo bado. Andika dai au bandika kiungo nami nitaendelea.",
    ),
}


def media_looked_at(items: list[str], language: str = "en") -> str:
    """One line naming what was looked at in a photo or video."""
    joined = ", ".join(items)
    return f"Nimeangalia: {joined}." if lang_of(language) == "sw" else f"Looked at: {joined}."


def t(key: str, language: str = "en", **values: object) -> str:
    """A fixed reply by name, in the requested language, with ``{placeholders}`` filled."""
    english, swahili = _TEXT[key]
    text = swahili if lang_of(language) == "sw" else english
    return text.format(**values) if values else text


def repeat_reply(reply: str, language: str = "en") -> str:
    """What to say instead of the exact same reply twice in a row.

    Keeps the last paragraph or sentence of the reply (it carries the next action) and
    the reference footer, and says that nothing has changed. Never longer than the reply.
    """
    paragraphs = [p for p in reply.strip().split("\n\n") if p.strip()]
    footer = ""
    if paragraphs and paragraphs[-1].startswith(("_Ref:", "_Kumbukumbu:", "Ref:", "Reference:")):
        footer = paragraphs.pop()
    if not paragraphs:
        return reply
    action = paragraphs[-1]
    if len(paragraphs) == 1:
        sentences = re.split(r"(?<=[.!?])\s+", action.strip())
        action = " ".join(sentences[-2:]) if len(sentences) > 2 else sentences[-1]
    text = f"{t('repeat_prefix', language)} {action}"
    return f"{text}\n\n{footer}" if footer else text


# Questions about Agent Zero itself. Answered from this fixed profile, never by a web
# search or the AI model, so the bot cannot describe itself as ChatGPT or another product.
_SELF_QUESTION = re.compile(
    r"\b("
    r"who\s+(are|r)\s+(you|u)|what\s+(are|r)\s+(you|u)\b(?!\s+(doing|saying|checking))"
    r"|who\s+(built|made|created|developed|designed|owns|runs|trained|programmed)\s+(you|u|this|agent\s*(zero|0))"
    r"|who\s+is\s+behind\s+(you|this|agent\s*(zero|0))"
    r"|are\s+(you|u)\s+(chat\s*gpt|gpt|open\s*ai|gemini|claude|an?\s+(ai|bot|robot)|a\s+human|human|real)"
    r"|(what|which)\s+(ai|model|llm|gpt)\b.*\b(you|agent\s*(zero|0))"
    r"|what\s+powers\s+(you|agent\s*(zero|0))|tell\s+me\s+about\s+(yourself|agent\s*(zero|0))"
    r"|wewe\s+ni\s+nani|nani\s+(alikutengeneza|aliyekutengeneza|amekutengeneza)"
    r"|umetengenezwa\s+na\s+nani|wewe\s+ni\s+(chatgpt|gpt|roboti|binadamu)"
    r")",
    re.IGNORECASE,
)


def is_question_about_agent_zero(text: str) -> bool:
    return bool(_SELF_QUESTION.search(" ".join(text.split())))


def about_agent_zero(
    builder: str = "Sinaps Technology", site_url: str | None = None, language: str = "en"
) -> str:
    if lang_of(language) == "sw":
        lines = [
            f"Mimi ni *Agent Zero*, msaidizi wa kukagua madai, nilijengwa na {builder} "
            "(Nairobi, Kenya). Nakagua dai kwa vyanzo vya umma na kukuonyesha viungo vyake.",
            "Mimi ni msaidizi wa AI; watu hukagua na kuamua matokeo ya mwisho.",
        ]
        if site_url:
            lines.append(f"Jinsi ninavyofanya kazi: {site_url.rstrip('/')}/methodology")
        lines.append("Nitumie dai au kiungo.")
        return "\n\n".join(lines)
    lines = [
        f"I’m *Agent Zero*, a fact-checking assistant built by {builder} in Nairobi, Kenya. "
        "I check claims against public sources and show you the links.",
        "I’m an AI assistant, so I can make mistakes. You decide what to believe.",
    ]
    if site_url:
        lines.append(f"How I work: {site_url.rstrip('/')}/methodology")
    lines.append("Send me a claim or a link.")
    return "\n\n".join(lines)
