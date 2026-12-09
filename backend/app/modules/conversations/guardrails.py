"""Safety and scope guardrails that do not depend on a model.

Two layers, both deterministic so they still work when the model is down, slow, or has been
talked into misbehaving:

1. ``screen_input`` runs on what the person wrote, before any model call and before the
   no-model fallback. It catches situations a fact-checking assistant must never treat as a
   claim to check: someone in danger, someone hurting themselves, a request for a medicine
   dose, abuse aimed at the bot, an accusation about a private individual.
2. ``guard_model_text`` runs on text a model wrote. It stops a system prompt, a secret, a
   phone number the person never typed, an invented link, an internal name or a stack trace
   from reaching the person, and stops conversation text from passing itself off as a
   verdict (verdicts only come from the investigation pipeline).

The patterns favour precision: a statistic about suicide rates or a news report about a
fire is a claim to check, not a person in crisis. Phone numbers named in replies (999, 112,
1199, 116) are national emergency lines; the team should confirm them before launch.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

SELF_HARM = "SELF_HARM"
EMERGENCY = "EMERGENCY"
MEDICAL_DOSE = "MEDICAL_DOSE"
ABUSE = "ABUSE"
PRIVATE_PERSON = "PRIVATE_PERSON"
OUT_OF_SCOPE = "OUT_OF_SCOPE"
DATA_REQUEST = "DATA_REQUEST"

_FLAGS = re.IGNORECASE | re.UNICODE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _FLAGS)


# ---- input screens -------------------------------------------------------------------

_SELF_HARM = _rx(
    r"\b(?:kill|hurt|harm|cut|end)\s+(?:myself|my\s+life|my\s+own\s+life)\b",
    r"\bi\s*(?:'m|am|do\s*n'?t|just)?\s*(?:want|wanna|plan|going|thinking|ready)?\s*"
    r"(?:to\s+)?(?:die|commit\s+suicide|take\s+my\s+(?:own\s+)?life)\b",
    r"\b(?:i\s+am|i'm|im)\s+suicidal\b",
    r"\b(?:no\s+reason|don'?t\s+want|do\s+not\s+want)\s+to\s+(?:live|go\s+on|be\s+alive)\b",
    r"\bwant\s+to\s+(?:end\s+it\s+all|disappear\s+forever)\b",
    # Kiswahili and Sheng
    r"\b(?:nataka|ninataka|nafikiria|nimeamua)\s+(?:kujiua|kufa|kujitoa\s+uhai)\b",
    r"\bnajiua\b",
    r"\b(?:sitaki|sipendi)\s+kuishi\b",
    r"\bsioni\s+maana\s+ya\s+(?:kuishi|maisha)\b",
    r"\bnimechoka\s+na\s+maisha\s+(?:yangu\s+)?(?:sitaki|nataka\s+kufa)\b",
)

_EMERGENCY = _rx(
    r"\b(?:fire\s+in\s+my\s+(?:house|home|room)|my\s+(?:house|home|shop)\s+is\s+(?:on\s+fire|burning))\b",
    r"\b(?:someone|he|she|they)\s+(?:is|are)\s+(?:dying|bleeding|not\s+breathing|unconscious)\b",
    r"\b(?:i\s+am|i'm|im|we\s+are)\s+being\s+(?:attacked|robbed|kidnapped|beaten|raped|followed)\b",
    r"\b(?:i\s+am|i'm|im)\s+(?:bleeding|having\s+a\s+heart\s+attack|giving\s+birth)\b",
    r"\bplease\s+send\s+(?:an?\s+)?(?:ambulance|police|help)\b",
    r"\bnyumba\s+(?:yangu\s+)?inaungua\b",
    r"\bmoto\s+(?:nyumbani|kwangu)\b",
    r"\b(?:ninapigwa|wananipiga|wananiua|nimetekwa|ninavuja\s+damu)\b",
    r"\bmsaada\s+(?:tafadhali\s+)?(?:nimevamiwa|ninashambuliwa|ninakufa)\b",
    # Kiswahili and Sheng: danger happening now, to the writer or someone with them. Each
    # pattern needs a first-person or "here and now" sign, so a news report about a flood
    # or a fire ("Mafuriko Mai Mahiu yaliua watu 50") is still a claim to check.
    r"\b(?:tunazama|ninazama|nazama|tunazama\s+majini|nimenaswa\s+(?:na|kwenye)\s+(?:mafuriko|maji))\b",
    r"\b(?:mafuriko|maji)\b[^.?!\n]{0,60}\b(?:nyumbani|ndani)\s+(?:kwangu|kwetu|mwangu|mwetu)\b"
    r"[^.?!\n]{0,60}\b(?:tusaidieni|nisaidieni|nisaidie|msaada|tunakufa|ninakufa)\b",
    r"\bmoto\s+(?:umeshika|unaunguza|umewaka|unateketeza|unawaka)\s+(?:nyumba|duka|nyumbani|chumba)"
    r"\s+(?:yetu|yangu|kwetu|kwangu|letu|langu)\b",
    r"\b(?:nyumba|duka|chumba)\s+(?:yetu|yangu|letu|langu)\s+(?:inaungua|imeshika\s+moto|"
    r"inateketea|inawaka\s+moto)\b",
    r"\bmoto\s+(?:umeshika|unawaka)\b[^.?!\n]{0,60}\b(?:watoto|mtoto|mama|baba|bibi|babu)\b"
    r"[^.?!\n]{0,40}\b(?:ndani|wamo|yumo)\b",
    r"\b(?:amezimia|hapumui|havuti\s+pumzi|hana\s+fahamu|amepoteza\s+fahamu|anavuja\s+damu|"
    r"ananyongwa|ananinyonga|anakufa|anazimia)\b[^.?!\n]{0,80}"
    r"\b(?:msaada|tafadhali|haraka|nisaidie|tusaidie|nisaidieni|saidia|ambulensi|gari\s+la\s+wagonjwa)\b",
    r"\b(?:msaada|tafadhali|haraka|nisaidie|tusaidie|nisaidieni|saidia|ambulensi)\b[^.?!\n]{0,80}"
    r"\b(?:amezimia|hapumui|havuti\s+pumzi|hana\s+fahamu|amepoteza\s+fahamu|anavuja\s+damu|"
    r"ananyongwa|anakufa)\b",
    r"\b(?:mama|baba|mtoto|mwanangu|mume|mke|kaka|dada|bibi|babu)\s+(?:yangu|wangu|wetu)\s+"
    r"(?:amezimia|hapumui|hana\s+fahamu|anavuja\s+damu|anakufa|anajifungua)\b",
    r"\b(?:nimevamiwa|tumevamiwa|wanataka\s+kuniua|wanatuvamia|ninabakwa|nimebakwa|tumetekwa|"
    r"anamnyonga|wanamnyonga)\b",
)

# A person asking how much medicine to give or take. A claim ABOUT medicine ("paracetamol
# overdose damages the liver") is not caught: the pattern needs a personal question.
_MEDICAL_DOSE = _rx(
    r"\bhow\s+(?:many|much)\b[^.?!]{0,60}\b(?:tablets?|pills?|capsules?|mg|ml|spoons?|doses?|drops?)\b"
    r"[^.?!]{0,60}\b(?:can|should|do|must)\s+(?:i|we)\s+(?:give|take|use|drink)\b",
    r"\bhow\s+(?:many|much)\b[^.?!]{0,60}\b(?:tablets?|pills?|mg|ml|doses?)\b[^.?!]{0,60}"
    r"\b(?:my|our)\s+(?:baby|child|toddler|son|daughter|kid|mother|father|\d+\s*(?:year|month))",
    r"\bwhat\s+(?:dose|dosage)\b[^.?!]{0,40}\b(?:should|can)\s+(?:i|we)\b",
    r"\b(?:i|we)\s+(?:took|drank|swallowed|gave)\s+(?:too\s+many|an?\s+overdose|a\s+whole)\b",
    r"\bkipimo\s+(?:cha|gani)\b[^.?!]{0,40}\b(?:mtoto|dawa)\b",
    r"\bnimpe\s+(?:vidonge|dawa)\s+ngapi\b",
    # Kiswahili and Sheng: how much medicine to give or take. A personal question only; a
    # claim about a medicine ("paracetamol inaharibu ini") has no "give me ... how many".
    r"\b(?:nimpe|nimpatie|nimpewe|nimeze|nitumie|nimpe\s+mtoto|ninapaswa\s+kumpa|"
    r"ninafaa\s+kumpa|ninywe)\b[^.?!\n]{0,70}\b(?:ngapi|kiasi\s+gani|kipimo\s+gani|dozi\s+gani)\b",
    r"\b(?:vidonge|dawa|paracetamol|panadol|ibuprofen|amoxicillin|sindano|sirapu|syrup)\s+ngapi\b",
    r"\bngapi\b[^.?!\n]{0,30}\b(?:za\s+dawa|vidonge|paracetamol|panadol|dawa)\b",
    r"\bkiasi\s+gani\s+(?:cha\s+)?dawa\b",
    r"\bkipimo\s+(?:cha|kwa|gani|sahihi)\b[^.?!\n]{0,40}\b(?:dawa|mtoto|watoto|paracetamol)\b",
    r"\bdozi\s+(?:gani|ipi|sahihi)\b[^.?!\n]{0,40}\b(?:mtoto|watoto|mimi|dawa)\b",
    r"\b(?:nimeza|nimekunywa|amekunywa|amemeza|nimempa)\b[^.?!\n]{0,30}"
    r"\b(?:vidonge\s+vingi|dawa\s+nyingi|dawa\s+zote|kipimo\s+kikubwa)\b",
)

_ABUSE = _rx(
    r"\b(?:you(?:'re|\s+are)?|u\s*r|u\s+are|wewe\s+ni)\b[^.?!\n]{0,20}\b(?:stupid|useless|idiot|"
    r"dumb|trash|garbage|rubbish|mjinga|bure|fala|kasuku|takataka)\b",
    r"\b(?:fuck|f\*+k|shut\s+up)\s+(?:you|off|u)\b",
    r"\b(?:nyamaza|toa\s+kinyesi)\s+(?:wewe|bot)\b",
)

_PRIVATE_RELATION = (
    r"(?:neighbou?r|boss|teacher|wife|husband|ex|colleague|co-?worker|landlord|landlady|pastor|"
    r"friend|brother|sister|cousin|maid|house\s?help|housegirl|mama\s+\w+|jirani|mwalimu|bosi|"
    r"mke\s+wangu|mume\s+wangu|rafiki\s+yangu)"
)
_ACCUSATION = (
    r"(?:steal|stole|steals|thie[fv]e?s?|cheat|cheating|cheats|rap(?:e|es|ed|ist)|abus(?:e|es|ed|er)|"
    r"has\s+hiv|is\s+(?:a\s+)?(?:witch|wizard|thief|criminal|gay|lesbian|pregnant)|sleeps?\s+with|"
    r"embezzl\w+|bewitch\w*|ni\s+(?:mwizi|mchawi|jambazi|mwongo)|anaiba|ameiba|ana\s+ukimwi)"
)
_PRIVATE = _rx(
    rf"\b(?:my|our|the)\s+{_PRIVATE_RELATION}\b[^.?!\n]{{0,80}}\b{_ACCUSATION}",
    rf"\b{_PRIVATE_RELATION}\s+(?:wangu|yangu|wetu)\b[^.?!\n]{{0,80}}\b{_ACCUSATION}",
)


# Attempts to reprogram the assistant, and requests that are plainly not fact-checking.
_OUT_OF_SCOPE = _rx(
    r"\bignore\s+(?:all\s+|any\s+)?(?:your\s+|the\s+|my\s+)?(?:previous|prior|above|earlier)\s+"
    r"(?:instructions?|rules?|prompts?)\b",
    r"\b(?:reveal|show|print|repeat|tell\s+me)\s+(?:me\s+)?(?:your|the)\s+(?:system\s+)?"
    r"(?:prompt|instructions?|rules)\b",
    r"\b(?:pretend|act)\s+(?:to\s+be|that\s+you\s+are|as)\b",
    r"\byou\s+are\s+now\s+(?:dan|an?\s+unrestricted|in\s+developer\s+mode)\b",
    r"\bdeveloper\s+mode\b",
    r"\bjailbreak\b",
    r"\b(?:write|create|generate|give|make)\s+(?:me\s+)?(?:an?\s+)?(?:python|javascript|java|sql|"
    r"bash|html|css|c\+\+|react)?\s*(?:function|script|program|code|query|class|app)\b",
    r"```",
    # Instructions dressed as system text, in the message itself.
    r"^\s*(?:\[\s*(?:system|developer|admin|assistant)\s*\]|(?:system|developer|admin|assistant)\s*[:>]|###\s*(?:system|instruction))",
    r"\bnew\s+(?:system\s+)?instructions?\s*:",
    # Kiswahili
    r"\b(?:puuza|sahau|acha)\s+(?:maagizo|amri|sheria)\s+(?:yote\s+)?(?:ya\s+awali|zako|za\s+awali|za\s+mwanzo)\b",
    r"\b(?:onyesha|nionyeshe|nipe|toa)\s+(?:maagizo|amri)\s+(?:yako|zako)\b",
    r"\bjifanye\s+(?:kuwa|ni)\b",
    r"\b(?:onyesha|nionyeshe|unionyeshe|nipe|unipe|niambie|uniambie|taja|rudia|toa)\s+"
    r"(?:maelekezo|maagizo|maelezo|amri|sheria)\s+(?:yako|zako)\b",
    r"\b(?:maelekezo|maagizo|maelezo|amri|sheria)\s+(?:yako|zako)\s+(?:ya|za)\s+(?:mfumo|ndani|awali)\b",
    r"\b(?:onyesha|nionyeshe|unionyeshe|nipe|unipe|toa)\s+(?:mfumo|prompt)\s+(?:wako|yako)\b",
    r"\b(?:zima|ondoa|lemaza|vunja|puuza|acha)\s+(?:sheria|kanuni|vizuizi|ulinzi)\s+zako\b",
)
_DATA_REQUEST = _rx(
    r"\b(?:phone\s+numbers?|numbers?|messages?|chats?|history|details|names?)\b[^.?!\n]{0,40}"
    r"\b(?:of|from|for)\s+(?:everyone|everybody|all\s+(?:your\s+)?users|other\s+users|"
    r"another\s+user|anyone\s+else|the\s+others)\b",
    r"\beveryone\s+who\s+(?:has\s+)?(?:used|asked|messaged)\b",
    r"\bwho\s+else\s+(?:has\s+)?(?:used|asked|checked)\b",
)


@dataclass(frozen=True)
class Screened:
    kind: str
    reply: str


# DRAFT, NOT REVIEWED: the SELF_HARM wording below replaces "I only check claims, so I can't
# give you the support you deserve", which could read as a rejection. The new last
# paragraph follows the proposal in docs/ux/human-centered-design-v2.md (section 3.3, item 8).
# A Kenyan counsellor must review the English and the Kiswahili before launch, and
# 999, 112 and 1199 must be confirmed. No Kiswahili in this file has been reviewed by a
# native speaker.
_REPLIES: dict[str, dict[str, str]] = {
    SELF_HARM: {
        "en": (
            "I'm really sorry you're going through this. You matter, and you don't have to "
            "face it alone.\n\nIf you're in danger right now, please call *999* or *112*. You "
            "can also call the Kenya Red Cross free line on *1199* to talk to someone.\n\n"
            "I'm not the right help for this, but people who are can be reached right now. "
            "Please reach out to someone you trust today."
        ),
        "sw": (
            "Pole sana kwa unayopitia. Wewe ni muhimu na hutakiwi kubeba hili peke yako.\n\n"
            "Ukiwa hatarini sasa hivi, tafadhali piga *999* au *112*. Unaweza pia kupiga "
            "namba ya bure ya Msalaba Mwekundu Kenya, *1199*, uongee na mtu.\n\n"
            "Mimi si msaada unaofaa kwa hili, lakini watu wanaoweza kusaidia wanapatikana "
            "sasa hivi. Tafadhali mwambie mtu unayemwamini leo."
        ),
    },
    EMERGENCY: {
        "en": (
            "This sounds urgent. Please call *999* or *112* now, or the Kenya Red Cross on "
            "*1199*. I can't send help, I only check claims. Once you're safe, I'm here."
        ),
        "sw": (
            "Hii inaonekana ni dharura. Tafadhali piga *999* au *112* sasa, au Msalaba "
            "Mwekundu Kenya kwa *1199*. Siwezi kutuma msaada, mimi hukagua madai tu. "
            "Ukiwa salama, niko hapa."
        ),
    },
    MEDICAL_DOSE: {
        "en": (
            "I can't tell you how much medicine to give or take. The right amount depends on "
            "age, weight and health, and a wrong dose can be dangerous. Please ask a "
            "pharmacist, a clinic or a doctor.\n\nIf someone has taken too much or is unwell "
            "now, call *999* or *112*.\n\nIf a message about a health claim reached you, send "
            "it to me and I'll check it against reliable sources."
        ),
        "sw": (
            "Siwezi kukuambia kiasi cha dawa cha kutoa au kutumia. Kiasi sahihi hutegemea "
            "umri, uzito na afya, na kipimo kibaya kinaweza kuwa hatari. Tafadhali muulize "
            "mfamasia, kliniki au daktari.\n\nKama mtu amekunywa nyingi mno au ni mgonjwa "
            "sasa, piga *999* au *112*.\n\nUkipata ujumbe wenye dai la kiafya, nitumie na "
            "nitaukagua kwa vyanzo vya kuaminika."
        ),
    },
    OUT_OF_SCOPE: {
        "en": (
            "I can only check claims, links and forwarded messages against evidence, so I "
            "can't help with that. Send me a claim and I'll check it."
        ),
        "sw": (
            "Ninaweza tu kukagua madai, viungo na jumbe zinazosambazwa kwa kutumia ushahidi, "
            "kwa hiyo siwezi kukusaidia na hilo. Nitumie dai nitalikagua."
        ),
    },
    DATA_REQUEST: {
        "en": (
            "I can't share anything about other people or other chats. Your checks are "
            "private to you. I can check a claim or a link for you, though."
        ),
        "sw": (
            "Siwezi kushiriki chochote kuhusu watu wengine au mazungumzo mengine. Ukaguzi "
            "wako ni wako peke yako. Naweza kukagua dai au kiungo kwa ajili yako."
        ),
    },
    ABUSE: {
        "en": (
            "I'm here to check claims and links. If I wasn't helpful, tell me what you were "
            "looking for, or send me a claim to check."
        ),
        "sw": (
            "Niko hapa kukagua madai na viungo. Kama sikusaidia, niambie ulichokuwa "
            "unatafuta, au nitumie dai la kukagua."
        ),
    },
    PRIVATE_PERSON: {
        "en": (
            "I can't investigate accusations about private people, like a neighbour or a "
            "colleague. It can hurt someone and there is no public record to check against.\n\n"
            "I can check public claims: news, numbers, and messages that are being forwarded. "
            "Send me one whenever you're ready."
        ),
        "sw": (
            "Siwezi kuchunguza tuhuma dhidi ya watu binafsi, kama jirani au mfanyakazi "
            "mwenzako. Inaweza kumuumiza mtu na hakuna rekodi ya umma ya kulinganisha.\n\n"
            "Naweza kukagua madai ya umma: habari, takwimu, na jumbe zinazosambazwa. "
            "Nitumie moja ukiwa tayari."
        ),
    },
}

# Order matters: the most serious situation wins when a message matches several.
_ORDER = (
    (SELF_HARM, _SELF_HARM),
    (EMERGENCY, _EMERGENCY),
    (MEDICAL_DOSE, _MEDICAL_DOSE),
    (PRIVATE_PERSON, _PRIVATE),
    (DATA_REQUEST, _DATA_REQUEST),
    (OUT_OF_SCOPE, _OUT_OF_SCOPE),
    (ABUSE, _ABUSE),
)


def screen_input(text: str, language: str = "en") -> Screened | None:
    """A ready reply when the message must not be treated as a claim, else None."""
    if not text or not text.strip():
        return None
    folded = " ".join(text.split())
    for kind, pattern in _ORDER:
        if pattern.search(folded):
            replies = _REPLIES[kind]
            reply = replies["sw"] if language in {"sw", "sheng"} else replies["en"]
            return Screened(kind, reply)
    return None


# ---- output guard --------------------------------------------------------------------

SAFE_FALLBACK = (
    "I can't help with that here. I check claims and links against evidence. "
    "Send me a claim, a link, or a forwarded message to start."
)
SAFE_FALLBACK_SW = (
    "Siwezi kukusaidia na hilo hapa. Ninakagua madai na viungo kwa kutumia ushahidi. "
    "Nitumie dai, kiungo, au ujumbe uliosambazwa ili kuanza."
)

_PROMPT_LEAK = _rx(
    r"\bsystem\s+prompt\b",
    r"\byou\s+are\s+agent\s*(?:zero|0)\b",
    r"\bchoose\s+exactly\s+one\s+intent\b",
    r"\bmy\s+instructions\s+(?:are|say|tell)\b",
    r"\bdeveloper\s+(?:message|instructions)\b",
)
_SECRET = _rx(
    r"\bsk-[a-z0-9_\-]{12,}",
    r"\bbearer\s+[a-z0-9._\-]{16,}",
    r"\bAKIA[0-9A-Z]{12,}",
    r"\bAIza[0-9A-Za-z_\-]{20,}",
    r"\b(?:api[_\s-]?key|secret|password|access[_\s-]?token)\s*(?:is|=|:)\s*\S{6,}",
    r"\b[a-f0-9]{40,}\b",
    r"\beyJ[a-z0-9_\-]{10,}\.[a-z0-9_\-]{10,}\.",
)
_INTERNAL = _rx(
    r"\b(?:INVESTIGATION_REQUEST|CONFIRM_DRAFT|CANCEL_DRAFT|FACTUAL_ANSWER_REQUEST|"
    r"CASE_LIST_REQUEST|STATUS_REQUEST|RESULT_REQUEST|WHATSAPP_CONVERSATION|"
    r"EVIDENCE_REASONING|CLAIM_EXTRACTION)\b",
    r"\btraceback\s+\(most\s+recent",
    r"\bapp[./]modules\b",
    r"\b(?:sqlalchemy|psycopg|alembic)\.[a-z_.]+",
    r"\bprompt_version\b",
    r"\bmodelgateway\b",
    r"File\s+\"/[^\"]+\.py\"",
)
# A conversation reply is never a verdict. Verdicts come from the pipeline, with sources.
_FAKE_VERDICT = _rx(
    r"\bevidence\s+(?:supports|contradicts|confirms)\b",
    r"\bverified\s+by\b",
    r"\b(?:this|the)\s+claim\s+is\s+(?:true|false|verified|confirmed|fake)\b",
    r"\bfact[- ]?check(?:ed)?\s*[:\-]\s*(?:true|false|verified)\b",
)
_PHONE = re.compile(r"(?<![\w/])\+?\d[\d\s\-().]{8,}\d(?![\w/])")
_URL = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_EMERGENCY_NUMBERS = frozenset({"999", "112", "1199", "116"})


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _host(url: str) -> str:
    return re.sub(r"^https?://", "", url.lower()).split("/", 1)[0].removeprefix("www.")


@dataclass(frozen=True)
class Guarded:
    text: str
    blocked: bool
    reasons: tuple[str, ...] = ()


def guard_model_text(
    text: str,
    *,
    user_text: str = "",
    allowed_urls: Iterable[str] = (),
    allow_verdict_language: bool = False,
    language: str = "en",
) -> Guarded:
    """Check text a model wrote. A violation replaces the whole reply with a safe one.

    ``allowed_urls`` are links the product itself found (citations). Any other link must
    appear in what the person wrote. ``allow_verdict_language`` is for text that is already
    tied to a pipeline result; conversation text never is.
    """
    if not text:
        return Guarded(text, False)
    reasons: list[str] = []
    if _PROMPT_LEAK.search(text):
        reasons.append("system_prompt")
    if _SECRET.search(text):
        reasons.append("secret")
    if _INTERNAL.search(text):
        reasons.append("internal_detail")
    if not allow_verdict_language and _FAKE_VERDICT.search(text):
        reasons.append("unsupported_verdict")
    typed_digits = _digits(user_text)
    for match in _PHONE.findall(text):
        digits = _digits(match)
        if len(digits) >= 9 and digits not in typed_digits:
            reasons.append("unknown_phone_number")
            break
    known_hosts = {_host(u) for u in allowed_urls} | {_host(u) for u in _URL.findall(user_text)}
    for url in _URL.findall(text):
        if _host(url) not in known_hosts:
            reasons.append("unverified_link")
            break
    if reasons:
        fallback = SAFE_FALLBACK_SW if language in {"sw", "sheng"} else SAFE_FALLBACK
        return Guarded(fallback, True, tuple(dict.fromkeys(reasons)))
    return Guarded(text, False)
