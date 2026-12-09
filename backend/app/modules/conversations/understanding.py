"""Deterministic reading of inbound WhatsApp text.

Pure functions: no database, network or settings. They back up the AI interpretation
(greetings need no model call, forwarded noise is removed before the model sees it, and
the no-model fallback can still tell a claim from a question) and never decide a verdict.
Handles English, Kiswahili, Sheng and mixed text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.conversations.messages import _EMOJI, clip

MAX_CLAIMS = 3

# --- Forwarded messages -----------------------------------------------------------------

# WhatsApp export prefixes: "[12/03/25, 14:05:33] Name: text" or "12/03/2025, 14:05 - Name: text".
_EXPORT_PREFIX = re.compile(
    r"^\s*\[?\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?\]?"
    r"\s*(?:-\s*)?[^:\n]{1,40}:\s*",
    re.IGNORECASE,
)

# Whole lines that are forwarding or chain-message noise rather than the claim itself.
_NOISE_LINE = re.compile(
    r"^\s*(?:"
    r"forwarded(?:\s+many\s+times)?|"
    r"imetumwa\s+tena|imesambazwa(?:\s+mara\s+nyingi)?|"
    r"~\s*[^\n]{0,40}|"
    r"read\s+more|soma\s+zaidi|"
    r"(?:please\s+|pls\s+|tafadhali\s+)?(?:share|forward|sambaza|tuma)\b(?=[^\n]{0,70}"
    r"(?:\d+|everyone|wote|kila\s+mtu|marafiki|friends|groups|makundi|watu|people))[^\n]{0,80}|"
    r"(?:share|forward|sambaza)\s+(?:this|hii)[^\n]{0,30}|"
    r"this\s+message\s+was\s+deleted|ujumbe\s+huu\s+ulifutwa|"
    r"[*_~=\-#.\s]{3,}"
    r")\s*$",
    re.IGNORECASE,
)

_FORWARD_MARKER = re.compile(r"forwarded|imetumwa\s+tena|imesambazwa", re.IGNORECASE)
_REPEATED_PUNCT = re.compile(r"([!?.])\1{2,}")


@dataclass(frozen=True)
class CleanedMessage:
    text: str
    forwarded: bool


def clean_message(text: str) -> CleanedMessage:
    """Remove forwarding labels, chat-export prefixes, emoji and chain-message noise.

    Falls back to the original wording when cleaning would leave nothing.
    """
    original = text or ""
    forwarded = bool(_FORWARD_MARKER.search(original[:200]))
    kept: list[str] = []
    for raw in original.splitlines():
        line = _EMOJI.sub("", raw)
        line = _EXPORT_PREFIX.sub("", line)
        line = _REPEATED_PUNCT.sub(r"\1", line).strip()
        if not line:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if _NOISE_LINE.match(line):
            continue
        kept.append(" ".join(line.split()))
    cleaned = "\n".join(kept).strip()
    if not cleaned:
        fallback = " ".join(_EMOJI.sub("", original).split())
        return CleanedMessage(fallback or original.strip(), forwarded)
    return CleanedMessage(cleaned, forwarded)


# --- Language ---------------------------------------------------------------------------

_SWAHILI = frozenset(
    "na ya wa kwa ni si hii huu hiki hizi hao huyo hiyo kuwa kwamba sana kweli ukweli "
    "uongo habari taarifa serikali watu mtu leo jana kesho sasa nimeona nimesikia "
    "inasemekana wamesema amesema alisema kuna hakuna je nini nani lini wapi kwa nini "
    "tafadhali asante pole sawa ndiyo ndio hapana bado tena pia lakini kama au "
    "rais waziri bei pesa shilingi imeripotiwa".split()
)
_SHENG = frozenset(
    "manze mresh msee wasee buda dem mbogi ngori ngoma noma fiti poa sawa doo mbao ocha "
    "ati eti niaje vipi form kubamba kuregeza wazimu mubaff jaba bonga kuvuta ule hio "
    "nduthi gava kanjo mathree matatu".split()
)
_ENGLISH = frozenset(
    "the is are was were of to and in that this it for on with has have had will be been "
    "not true false news says said according government president price new people from "
    "by an at as who what when where why how".split()
)

_WORD = re.compile(r"[a-zA-Z']+")


def detect_language(text: str) -> str:
    """Return "en", "sw", "sheng" or "mixed" from word lists (rough, for tone only)."""
    words = [w.lower() for w in _WORD.findall(text or "")]
    if not words:
        return "en"
    sw = sum(w in _SWAHILI for w in words)
    sheng = sum(w in _SHENG for w in words)
    en = sum(w in _ENGLISH for w in words)
    local = sw + sheng
    if local == 0:
        return "en"
    if en == 0:
        return "sheng" if sheng >= 2 or sheng > sw else "sw"
    if local >= 2 * en:
        return "sheng" if sheng >= 2 or sheng > sw else "sw"
    if en >= 2 * local and local < 2:
        return "en"
    return "mixed"


# --- Kind of message --------------------------------------------------------------------

GREETING = "GREETING"
THANKS = "THANKS"
QUESTION = "QUESTION"
CLAIM = "CLAIM"
EMPTY = "EMPTY"

_GREETING = re.compile(
    r"^(?:hi+|hey+|hello+|hallo|good\s+(?:morning|afternoon|evening|day)|habari(?:\s+(?:yako|yenu|za\s+\w+|gani))?|"
    r"mambo(?:\s+vipi)?|niaje|sasa|vipi|salamu|jambo|hujambo|shikamoo|"
    r"manze|oya|poa|za\s+asubuhi|hodi|wasup|whats?\s*up|sup)"
    r"(?:\s+(?:there|agent(?:\s*zero|\s*0)?|bot|bro|buda|msee|boss|rafiki|"
    r"yako|yenu|za\s+\w+|gani|mwanangu|fiti|sana|\w{3,10}))?[\s!.,?]*$",
    re.IGNORECASE,
)
_THANKS = re.compile(
    r"^(?:thanks?(?:\s+(?:a\s+lot|you|so\s+much))?|thank\s+you(?:\s+(?:so\s+much|very\s+much))?|"
    r"asante(?:\s+sana)?|shukran|nashukuru|ahsante|poa\s+sana|sawa\s+asante|cheers)[\s!.,]*$",
    re.IGNORECASE,
)

# "Is it true that X", "ni kweli X": a request to check X, even though phrased as a question.
_VERIFY_LEAD = re.compile(
    r"^\s*(?:"
    r"(?:please\s+|pls\s+|tafadhali\s+)?(?:is|was)\s+(?:it|this|that)\s+(?:really\s+)?true\s*(?:that\s+)?|"
    r"(?:please\s+|pls\s+)?(?:can\s+you\s+|could\s+you\s+)?(?:check|verify|confirm|fact[\s-]?check)\s+(?:if\s+|whether\s+|that\s+|this:?\s*)?|"
    r"(?:i\s+heard|i\s+saw|i\s+read|someone\s+(?:told|said)|they\s+say|people\s+are\s+saying|"
    r"is\s+it\s+(?:real|correct|right))\s*(?:me\s+)?(?:that\s+)?|"
    r"(?:ni|je\s+ni|ati\s+ni|eti\s+ni)\s+(?:kweli|ukweli|sahihi)\s*(?:kwamba|kuwa|kuhusu|ya\s+kuwa)?\s*|"
    r"(?:nimesikia|nimeona|nimesoma|naskia|nimeambiwa|wanasema|inasemekana|ati|eti)\s*(?:kwamba|kuwa|ya\s+kuwa)?\s*|"
    r"(?:tafadhali\s+)?(?:angalia|hakiki|thibitisha|chunguza)\s*(?:kama|kwamba|hii:?)?\s*"
    r")",
    re.IGNORECASE,
)
_WH_START = re.compile(
    r"^\s*(?:what|who|when|where|why|how|which|whose|can|could|do|does|did|will|would|should|"
    r"nini|nani|lini|wapi|kwa\s+nini|vipi|je|namna|jinsi|ipi|yupi)\b",
    re.IGNORECASE,
)


def strip_verify_lead(text: str) -> str:
    """Remove "is it true that" style lead-ins so the claim itself can be restated."""
    stripped = text.strip()
    for _ in range(2):
        updated = _VERIFY_LEAD.sub("", stripped, count=1).strip(" :,-")
        if updated == stripped or not updated:
            break
        stripped = updated
    stripped = stripped.rstrip("?").strip()
    return (stripped[:1].upper() + stripped[1:]) if stripped else text.strip()


def classify(text: str) -> str:
    """GREETING, THANKS, QUESTION (open question, not a claim to check), CLAIM or EMPTY."""
    flat = " ".join((text or "").split())
    if not flat:
        return EMPTY
    if _GREETING.match(flat):
        return GREETING
    if _THANKS.match(flat):
        return THANKS
    if _VERIFY_LEAD.match(flat) and len(strip_verify_lead(flat).split()) >= 3:
        return CLAIM
    if flat.endswith("?") or _WH_START.match(flat):
        return QUESTION
    return CLAIM


# --- Claims -----------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_URL = re.compile(r"https?://\S+", re.IGNORECASE)


def _is_checkable(sentence: str) -> bool:
    words = sentence.split()
    if _URL.search(sentence):
        return True
    if len(words) < 4:
        return False
    return classify(sentence) == CLAIM


def extract_claims(text: str, *, limit: int = MAX_CLAIMS) -> list[str]:
    """Split a message into up to `limit` distinct sentences that read as claims.

    A single claim stays whole. Questions, greetings and fragments are dropped, and the
    "is it true that" lead-in is removed so the claim can be restated plainly.
    """
    cleaned = clean_message(text).text
    pieces = [piece.strip() for piece in _SENTENCE_SPLIT.split(cleaned) if piece.strip()]
    claims: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        if not _is_checkable(piece):
            continue
        claim = strip_verify_lead(piece) if _VERIFY_LEAD.match(piece) else piece
        key = " ".join(claim.casefold().split()).rstrip(".!?")
        if key in seen:
            continue
        seen.add(key)
        claims.append(clip(claim, 300))
        if len(claims) == limit:
            break
    if not claims and classify(cleaned) in {CLAIM, QUESTION} and len(cleaned.split()) >= 4:
        claims.append(clip(strip_verify_lead(cleaned), 300))
    return claims


# --- Replies ----------------------------------------------------------------------------


def greeting_reply(language: str) -> str:
    if language in {"sw", "sheng"}:
        return (
            "Habari! Mimi ni Agent Zero. Ninakagua madai kwa kutumia vyanzo vya umma. "
            "Nitumie dai, kiungo au swali, nami nitakuonyesha nitakachokagua kabla ya "
            "kuanza. Andika *MSAADA* kuona amri."
        )
    return (
        "Hi! I check claims against public sources. Send me a claim, a link, or a "
        "question you want checked, and I’ll show you what I’ll check before I start. "
        "Reply *HELP* for the shortcuts."
    )


def thanks_reply(language: str) -> str:
    if language in {"sw", "sheng"}:
        return "Karibu. Nitumie dai lingine wakati wowote."
    return "You’re welcome. Send another claim whenever you’re ready."


_MEDIA_NAMES = {
    "image": "images and screenshots",
    "sticker": "stickers",
    "audio": "voice notes and audio",
    "voice": "voice notes and audio",
    "video": "videos",
    "document": "documents and files",
    "location": "locations",
    "contacts": "contact cards",
    "reaction": "reactions",
}


def unsupported_media_reply(message_type: str | None) -> str:
    """Say plainly what was not read and what is supported."""
    kind = _MEDIA_NAMES.get((message_type or "").lower())
    first = (
        f"I can’t read {kind} yet." if kind else "I can’t read that kind of message yet."
    )
    return (
        f"{first} I can read typed text and links.\n\n"
        "Type or paste the claim, or send the link to the post or article, and I’ll show "
        "you what I understood before I check it. If it is in a screenshot, type the "
        "main sentence."
    )
