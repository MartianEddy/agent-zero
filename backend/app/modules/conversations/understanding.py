"""Deterministic reading of inbound WhatsApp text.

Pure functions: no database, network or settings. They back up the AI interpretation
(greetings need no model call, forwarded noise is removed before the model sees it, and
the no-model fallback can still tell a claim from a question) and never decide a verdict.
Handles English, Kiswahili, Sheng and mixed text.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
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
    r"(?:please\s+|pls\s+|tafadhali\s+)?(?:share|forward|sambaza|tuma)\b(?!\s+(?:price|prices|holders?|"
    r"capital|market|of)\b)(?=[^\n]{0,70}"
    r"(?:\d+|everyone|wote|kila\s+mtu|marafiki|friends|groups|makundi|watu|people|wasee|mbogi))[^\n]{0,80}|"
    r"(?:share|forward|sambaza)\s+(?:this|hii)[^\n]{0,30}|"
    r"this\s+message\s+was\s+deleted|ujumbe\s+huu\s+ulifutwa|"
    r"[*_~=\-#.\s]{3,}"
    r")\s*$",
    re.IGNORECASE,
)

# Chain-message noise inside a line ("Fuel will rise tomorrow. Tuma kwa wote."). Only short
# imperative sentences that start with a forwarding verb are dropped, so a claim such as
# "Safaricom share price rose 20 percent" is never touched.
_CHAIN_VERB = (
    r"(?:tuma|sambaza|forward|share|peleka|mpelekee|wapelekee|msambazie|wasambazie|isambaze|"
    r"pass\s+(?:it\s+)?on|spread)"
)
_CHAIN_TARGET = (
    r"(?:wote|kila\s+mtu|marafiki|rafiki|friends|everyone|everybody|groups?|makundi|vikundi|"
    r"watu|people|wasee|mbogi|mresh|ma-?group|contacts|jamaa|familia|family|"
    r"(?:kwa|to|na)\s+(?:watu\s+|people\s+|friends\s+|contacts\s+|groups?\s+)?\d+)"
)
_CHAIN_SENTENCE = re.compile(
    r"^\s*(?:(?:tafadhali|pls|please|usisahau\s+kuwa?tumia|usisahau\s+kutuma|usikae\s+nayo|"
    r"usiache\s+kusambaza)[\s,.!]*)?"
    rf"{_CHAIN_VERB}\b(?!\s+(?:price|prices|holders?|capital|market|of)\b)"
    rf"[^.!?\n]{{0,60}}?\b{_CHAIN_TARGET}\b[^.!?\n]{{0,60}}[.!]*\s*$",
    re.IGNORECASE,
)
_CHAIN_FREE = re.compile(
    r"^\s*(?:usikae\s+nayo(?:[,.!]\s*\w+(?:\s+\w+){0,3})?|(?:sambaza|tuma)\s+(?:haraka|sasa|kabla\s+haijafutwa)|"
    r"share\s+before\s+(?:it(?:'s|\s+is)\s+)?deleted|forward\s+as\s+received|"
    r"mungu\s+(?:akubariki|akubariki\s+ukituma)|god\s+bless(?:\s+you)?(?:\s+if\s+you\s+share)?|"
    r"amen|tuma\s+hii\s+(?:kwa|haraka)[^.!?\n]{0,40}|bless(?:ed)?\s+if\s+you\s+(?:share|send)"
    r"[^.!?\n]{0,30})[\s,.!]*$",
    re.IGNORECASE,
)
_INLINE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _is_chain_noise(sentence: str) -> bool:
    return len(sentence.split()) <= 16 and bool(
        _CHAIN_SENTENCE.match(sentence) or _CHAIN_FREE.match(sentence)
    )


def _drop_noise_sentences(line: str) -> str:
    parts = _INLINE_SPLIT.split(line)
    return " ".join(part for part in parts if not _is_chain_noise(part))


# A quoted forward arrives as "> Forwarded many times" and "> text".
# The quote marks are not part of the claim.
_QUOTE_MARK = re.compile(r"^\s*(?:>\s*)+")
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
        line = _QUOTE_MARK.sub("", _EMOJI.sub("", raw))
        line = _EXPORT_PREFIX.sub("", line)
        line = _REPEATED_PUNCT.sub(r"\1", line).strip()
        if not line:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if _NOISE_LINE.match(line):
            continue
        line = _drop_noise_sentences(" ".join(line.split()))
        if line:
            kept.append(line)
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
    "rais waziri bei pesa shilingi imeripotiwa "
    "kuhusu wote yote hawa wale hapa huko mimi wewe yeye sisi wao ndani kila tu hata kwenye "
    "katika baada kabla lazima itakuwa wameamua imetangazwa itapanda imepanda zimefungwa "
    "shule mafuta mtihani matokeo mwalimu walimu wanafunzi kaunti gavana uchaguzi kura "
    "ushuru kodi hospitali ugonjwa chanjo kwamba kutoka kuanzia mwezi wiki mwaka".split()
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
# First words of a typed Kiswahili command. A short message that starts with one is Kiswahili.
_SW_COMMAND_WORDS = frozenset(
    "msaada hali matokeo jibu historia ghairi ndiyo ndio vyanzo mpya badilisha simamisha "
    "jaribu".split()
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


def _langid_pick(text: str) -> str | None:
    """English or Kiswahili from py3langid when the word lists cannot tell.

    Imported on first use: the model loads slowly and most turns never need it. Returns
    None when the library is missing, fails, or is not clearly sure.
    """
    try:
        import py3langid

        scores = dict(py3langid.rank(text))
        en, sw = scores.get("en"), scores.get("sw")
    except Exception:  # noqa: BLE001 - a missing or broken model must never stop a reply
        return None
    if en is None or sw is None or abs(en - sw) < 5:
        return None
    return "en" if en > sw else "sw"


_CODE_TOKEN = re.compile(r"\b[A-Za-z0-9-]*\d[A-Za-z0-9-]*\b")


def reply_language(text: str, recent: Sequence[str] = (), stored: str | None = None) -> str:
    """The language to reply in this turn: "en" or "sw" (Sheng and mixed text get "sw").

    Chosen from the current message first, then the person's recent messages, then the
    language saved for this conversation, then English. A short message such as "yes" or
    "HELP" never flips the language. Plain Kiswahili is used for Sheng on purpose: Sheng
    changes by area and age, and replying in it can read as mocking.
    """
    text = _CODE_TOKEN.sub(" ", text or "")  # preview codes and references carry no language
    words = [w.lower() for w in _WORD.findall(text)]
    if words and words[0] in _SW_COMMAND_WORDS and len(words) <= 3:
        return "sw"
    label = detect_language(text)
    if label in {"sw", "sheng"}:
        return "sw"
    if label == "en" and len(words) >= 3 and any(w in _ENGLISH for w in words):
        return "en"
    if label == "mixed":
        sw = sum(w in _SWAHILI or w in _SHENG for w in words)
        en = sum(w in _ENGLISH for w in words)
        if sw != en:
            return "sw" if sw > en else "en"
    if len(words) >= 3:
        picked = _langid_pick(text)
        if picked:
            return picked
    for earlier in reversed(list(recent)):
        label = detect_language(earlier)
        if label in {"sw", "sheng"}:
            return "sw"
        if label == "en" and len(earlier.split()) >= 3:
            return "en"
    return stored if stored in {"en", "sw"} else "en"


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

# The request itself, without a claim: "ni kweli?", "is this true?", "thibitisha hii".
_REQUEST_PHRASE = (
    r"(?:(?:je[,\s]+)?(?:ni|hii\s+ni|hili\s+ni)\s+(?:kweli|ukweli|sahihi)"
    r"(?:\s+(?:hii|hiyo|hili|habari\s+hii))?"
    r"|(?:is|are)\s+(?:this|that|it|these)\s+(?:really\s+)?(?:true|real|correct|legit|fake|right|genuine)"
    r"|(?:please\s+|pls\s+|tafadhali\s+)?(?:check|verify|confirm)\s+(?:this|it|if\s+(?:this|it)\s+is\s+true)"
    r"|(?:hii\s+)?(?:habari\s+hii\s+)?ni\s+ya\s+kweli|ni\s+feki|ni\s+uongo|true\s+or\s+fake"
    r"|(?:tafadhali\s+)?(?:thibitisha|hakiki)(?:\s+hii)?)"
)
_REQUEST_ONLY = re.compile(rf"^\W*{_REQUEST_PHRASE}\W*$", re.IGNORECASE)
_REQUEST_TRAILING = re.compile(
    rf"[\s,.:;\-]*(?<![A-Za-z]){_REQUEST_PHRASE}\s*[?!.]*\s*$", re.IGNORECASE
)


def is_request_only(text: str) -> bool:
    """True for a message that only asks "is this true?" with no claim of its own."""
    return bool(_REQUEST_ONLY.match(" ".join((text or "").split())))


def strip_trailing_request(text: str) -> str:
    """Remove a closing "ni kweli?" or "is this true?" from a claim, keeping the claim."""
    flat = " ".join((text or "").split())
    if _REQUEST_ONLY.match(flat):
        return flat
    stripped = _REQUEST_TRAILING.sub("", flat).strip()
    return stripped if len(stripped.split()) >= 3 else flat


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


# --- Kenyan topics ------------------------------------------------------------------------
# Subjects of typical forwarded claims. Used to treat a short headline as a claim to check
# and to give the conversation a plain note on unofficial election figures. The words are
# matched, never trusted: nothing here decides a verdict.
_TOPIC_PATTERNS: dict[str, re.Pattern[str]] = {
    "election": re.compile(
        r"\b(?:iebc|elections?|by-?elections?|uchaguzi|kura|ballots?|voters?|wapiga\s+kura|"
        r"tally|tallies|tallying|form\s*34[abc]|polls?|presidential\s+race)\b",
        re.IGNORECASE,
    ),
    "fuel": re.compile(
        r"\b(?:fuel|petrol|diesel|kerosene|epra|mafuta|petroli|dizeli|cooking\s+gas|lpg)\b",
        re.IGNORECASE,
    ),
    "tax": re.compile(
        r"\b(?:kra|tax(?:es|ation)?|ushuru|kodi|vat|paye|finance\s+bill|housing\s+levy|nssf|"
        r"itax|turnover\s+tax)\b",
        re.IGNORECASE,
    ),
    "mpesa": re.compile(
        r"\b(?:m[\s-]?pesa|safaricom|airtel\s+money|fuliza|paybill|till\s+number|sim\s+swap|"
        r"hustler\s+fund|okoa\s+jahazi)\b|\*\d{3}#",
        re.IGNORECASE,
    ),
    "school": re.compile(
        r"\b(?:kcse|kcpe|kpsea|knec|schools?|shule|mtihani|exams?|cbc|tsc|teachers?|walimu|"
        r"helb|universit(?:y|ies)|chuo\s+kikuu|form\s+one|grade\s+(?:six|seven|eight|nine|\d))\b",
        re.IGNORECASE,
    ),
    "county": re.compile(
        r"\b(?:county|counties|kaunti|governor|gavana|mcas?|city\s+hall|ward\s+rep)\b",
        re.IGNORECASE,
    ),
    "health": re.compile(
        r"\b(?:cholera|covid|corona|ebola|mpox|malaria|hiv|aids|cancer|vaccines?|vaccination|"
        r"chanjo|ugonjwa|outbreak|mlipuko|hospital|hospitali|ministry\s+of\s+health|"
        r"herbal|cure|tiba|nhif|sha)\b",
        re.IGNORECASE,
    ),
    "sports": re.compile(
        r"\b(?:transfers?|harambee\s+stars|gor\s+mahia|afc\s+leopards|tusker|premier\s+league|"
        r"afcon|fifa|caf|olympics?|marathon|kipchoge|football|soccer|rugby|shujaa|"
        r"manchester|arsenal|chelsea|liverpool|barcelona|real\s+madrid)\b",
        re.IGNORECASE,
    ),
}
_TALLY = re.compile(
    r"\b(?:tally|tallies|tallying|unofficial|provisional|results?|matokeo|leading|leads?|"
    r"winning|won|ameshinda|anaongoza|ahead|percent|votes|form\s*34[abc]|live|"
    r"count(?:ing)?|hesabu|projection|projected)\b|%",
    re.IGNORECASE,
)


def claim_topics(text: str) -> list[str]:
    """Topic names found in the text (election, fuel, tax, mpesa, school, county, health,
    sports), most specific first. Empty when nothing matches."""
    return [name for name, pattern in _TOPIC_PATTERNS.items() if pattern.search(text or "")]


def mentions_unofficial_tally(text: str) -> bool:
    """True when the text is about election figures that may not be final: a tally, a
    projection, who is leading. The conversation then says the IEBC declares the result."""
    return bool(
        _TOPIC_PATTERNS["election"].search(text or "") and _TALLY.search(text or "")
    )


def classify(text: str) -> str:
    """GREETING, THANKS, QUESTION (open question, not a claim to check), CLAIM or EMPTY."""
    flat = " ".join((text or "").split())
    if not flat:
        return EMPTY
    if _GREETING.match(flat):
        return GREETING
    if _THANKS.match(flat):
        return THANKS
    if is_request_only(flat):
        return QUESTION
    core = strip_trailing_request(flat)
    if core != flat and len(core.split()) >= 4:
        # "<claim> ni kweli?": the person is asking us to check the claim before the question.
        return CLAIM
    if _VERIFY_LEAD.match(flat) and len(strip_verify_lead(flat).split()) >= 3:
        return CLAIM
    if flat.endswith("?") or _WH_START.match(flat):
        return QUESTION
    return CLAIM


# --- Claims -----------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_URL_ONLY = re.compile(r"^\s*(?:https?://\S+\s*)+$", re.IGNORECASE)
_LIST_ITEM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-•*]\s)\s*")


def _is_checkable(sentence: str) -> bool:
    words = sentence.split()
    if _URL.search(sentence):
        return True
    if len(words) < 3 or (len(words) == 3 and not claim_topics(sentence)):
        return False
    return classify(sentence) == CLAIM


def _clip_with_links(claim: str, limit: int = 300) -> str:
    """Clip the words to `limit`, never cutting a link that was sent with them."""
    links = _URL.findall(claim)
    if not links or _URL_ONLY.match(claim):
        return clip(claim, limit)
    words = _URL.sub("", claim)
    link_text = " ".join(links)
    return f"{clip(words, max(60, limit - len(link_text) - 1))} {link_text}".strip()


def _attach_links(pieces: list[str]) -> list[str]:
    """A link sent with a claim belongs to that claim, not to a second claim of its own."""
    merged: list[str] = []
    pending: list[str] = []
    for piece in pieces:
        if _URL_ONLY.match(piece):
            if merged and not _URL_ONLY.match(merged[-1]):
                merged[-1] = f"{merged[-1]} {piece}"
            else:
                pending.append(piece)
            continue
        merged.append(f"{piece} {' '.join(pending)}" if pending else piece)
        pending = []
    return [*merged, *pending]


def extract_claims(text: str, *, limit: int = MAX_CLAIMS) -> list[str]:
    """Split a message into up to `limit` distinct sentences that read as claims.

    A single claim stays whole. Questions, greetings and fragments are dropped, the
    "is it true that" lead-in and a closing "ni kweli?" are removed, and a link sent with a
    claim stays attached to it.
    """
    cleaned = clean_message(text).text
    pieces = [
        _LIST_ITEM.sub("", piece.strip())
        for piece in _SENTENCE_SPLIT.split(cleaned)
        if piece.strip()
    ]
    claims: list[str] = []
    seen: set[str] = set()
    for piece in _attach_links([p for p in pieces if p]):
        if not _is_checkable(piece):
            continue
        claim = strip_trailing_request(piece)
        claim = strip_verify_lead(claim) if _VERIFY_LEAD.match(claim) else claim
        key = " ".join(claim.casefold().split()).rstrip(".!?")
        if key in seen:
            continue
        seen.add(key)
        claims.append(_clip_with_links(claim, 300))
        if len(claims) == limit:
            break
    if not claims and not is_request_only(cleaned):
        core = strip_trailing_request(cleaned)
        enough = len(core.split()) >= 4 or (len(core.split()) == 3 and claim_topics(core))
        if enough and classify(cleaned) in {CLAIM, QUESTION}:
            claims.append(_clip_with_links(strip_verify_lead(core), 300))
    return claims


# --- Replies ----------------------------------------------------------------------------
# Kiswahili wording here comes from docs/ux/human-centered-design-v2.md section 3.3
# (greeting) and is otherwise written for this release. NOT yet reviewed by a native
# Kiswahili speaker: thanks_reply (sw), unsupported_media_reply (sw), _MEDIA_NAMES_SW.


def _is_sw(language: str) -> bool:
    return language in {"sw", "sheng"}


def greeting_reply(language: str) -> str:
    if _is_sw(language):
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
    if _is_sw(language):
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
_MEDIA_NAMES_SW = {
    "image": "picha",
    "sticker": "vibandiko",
    "audio": "ujumbe wa sauti",
    "voice": "ujumbe wa sauti",
    "video": "video",
    "document": "hati na faili",
    "location": "mahali",
    "contacts": "kadi za mawasiliano",
    "reaction": "miitikio",
}


def unsupported_media_reply(
    message_type: str | None, language: str = "en", *, media_enabled: bool | None = None
) -> str:
    """Say plainly what was not read and what is supported."""
    from app.modules.conversations import messages as copy

    key = (message_type or "").lower()
    if copy.media_enabled() if media_enabled is None else media_enabled:
        # Photos and videos are read now; only what is still unsupported is named.
        if key in {"audio", "voice"}:
            return copy.t("media_voice", language)
        if key == "document":
            return copy.t("media_document", language)
        if key in {"image", "video"}:
            return copy.t("media_unreadable", language)
    if _is_sw(language):
        kind = _MEDIA_NAMES_SW.get(key)
        first = f"Siwezi kusoma {kind} bado." if kind else "Siwezi kusoma ujumbe wa aina hiyo bado."
        return (
            f"{first} Ninaweza kusoma maandishi na viungo.\n\n"
            "Andika au bandika dai, au tuma kiungo cha chapisho au makala. Nitakuonyesha "
            "nilichoelewa kabla ya kukagua. Kama liko kwenye picha, andika sentensi kuu."
        )
    kind = _MEDIA_NAMES.get(key)
    first = f"I can’t read {kind} yet." if kind else "I can’t read that kind of message yet."
    return (
        f"{first} I can read typed text and links.\n\n"
        "Type or paste the claim, or send the link to the post or article. I’ll show "
        "you what I understood before I check it. If it is in a screenshot, type the "
        "main sentence."
    )


# --- Opinions, predictions and open questions -----------------------------------------------
# Used only by the no-model fallback, so a claim preview is not offered for something that
# cannot be fact-checked. Conservative: a rumour about tomorrow ("fuel will go up
# tomorrow") is still a claim.
_OPINION = re.compile(
    r"\b(?:is|are|was|were|ni)\s+(?:by\s+far\s+)?(?:the\s+)?(?:worst|best|greatest|"
    r"(?:very\s+|so\s+|really\s+)?(?:bad|terrible|awful|horrible|useless|stupid|incompetent|"
    r"amazing|wonderful|brilliant|corrupt|evil|disgusting))\b"
    r"|\b(?:i\s+(?:think|believe|feel|love|hate)|in\s+my\s+opinion|imo)\b"
    r"|\b(?:nadhani|ninaamini|kwa\s+maoni\s+yangu|napenda|nachukia)\b"
    r"|\b(?:mbaya|bora|mzuri)\s+zaidi\b|\b(?:mbaya|bora)\s+kuliko\b",
    re.IGNORECASE,
)
_FUTURE_CUE = re.compile(
    r"\b(?:will|shall|going\s+to|atashinda|atakuwa|ataongoza|itashinda|itakuwa|watashinda)\b",
    re.IGNORECASE,
)
_FUTURE_TIME = re.compile(
    r"\b(?:20(?:2[7-9]|[3-9]\d)|next\s+(?:year|election|decade|century)|mwaka\s+ujao|"
    r"uchaguzi\s+ujao|miaka\s+ijayo|in\s+the\s+future)\b",
    re.IGNORECASE,
)
_OPEN_QUESTION = re.compile(
    r"^\s*(?:what|who|when|where|why|how|which|whose|nini|nani|lini|wapi|kwa\s+nini|"
    r"vipi|jinsi|namna|ipi|yupi)\b",
    re.IGNORECASE,
)


def looks_like_opinion(text: str) -> bool:
    """A judgement ("the worst leader", "I think ...") rather than a fact."""
    return bool(_OPINION.search(" ".join((text or "").split())))


def looks_like_prediction(text: str) -> bool:
    """A statement about a far or unnamed future ("will win in 2027"), not a rumour about now."""
    flat = " ".join((text or "").split())
    return bool(_FUTURE_CUE.search(flat) and _FUTURE_TIME.search(flat))


def is_open_question(text: str) -> bool:
    """A what, why, how or who question. "Is it true that ..." is a claim, not this."""
    flat = " ".join((text or "").split())
    if not flat or _VERIFY_LEAD.match(flat) or is_request_only(flat):
        return False
    if not _OPEN_QUESTION.match(flat):
        return False
    pieces = [p for p in _SENTENCE_SPLIT.split(flat) if p.strip()]
    if any(len(p.split()) >= 4 and not p.rstrip().endswith("?") for p in pieces[1:]):
        return False  # a question followed by a statement still holds a claim
    return flat.endswith("?") or len(flat.split()) < 12
