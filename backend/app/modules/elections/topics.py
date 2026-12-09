"""Detect whether a text is about a Kenyan election, and what kind of claim it makes.

Pure functions, no I/O, no model. Precision matters more than recall here: a false positive
makes an ordinary claim wait for an official source, so the detector wants either one
unmistakable election term (IEBC, Form 34A, "kupiga kura") or two different weak signals
(for example "election" and "results"). A club captain's election, a lottery draw (a
"kura" in Kiswahili is also a draw) or a news line that merely names the IEBC does not
trigger strict handling.

Languages: English, Kiswahili and Sheng. Kenyans mix them in one message, so every pattern
set is applied to every text; ``language`` is only a hint that stops a bare Kiswahili word
from counting in a message the caller already knows is English.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

RESULTS = "RESULTS"
DATES_AND_PROCESS = "DATES_AND_PROCESS"
REGISTRATION = "REGISTRATION"
CANDIDATES = "CANDIDATES"
ALLEGATION_OF_FRAUD = "ALLEGATION_OF_FRAUD"
OTHER = "OTHER"

KINDS = (RESULTS, DATES_AND_PROCESS, REGISTRATION, CANDIDATES, ALLEGATION_OF_FRAUD, OTHER)

_FLAGS = re.IGNORECASE | re.UNICODE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _FLAGS)


# One of these alone is an election topic.
_STRONG = _rx(
    r"\bIEBC\b",
    r"\bindependent\s+electoral\s+and\s+boundar(?:y|ies)\s+commission\b",
    r"\belectoral\s+commission\b",
    r"\bform\s*-?\s*34\s*-?\s*[abc]\b",
    r"\bfomu\s*(?:ya\s*)?34\s*-?\s*[abc]\b",
    r"\bkiems\b",
    r"\breturning\s+officers?\b",
    r"\bmsimamizi\s+wa\s+uchaguzi\b",
    r"\bgeneral\s+elections?\b",
    r"\bpresidential\s+(?:election|petition|results?|tally)\b",
    r"\buchaguzi\s+mkuu\b",
    r"\buchaguzi\s+wa\s+(?:rais|urais|gavana|ubunge|useneta)\b",
    r"\bvoter\s+(?:registration|register|roll|cards?)\b",
    r"\b(?:registered|new)\s+voters\b",
    r"\busajili\s+wa\s+wapiga\s+kura\b",
    r"\bkadi\s+ya\s+(?:mpiga|kupiga)\s+kura\b",
    r"\bkujiandikisha\s+(?:kama\s+)?(?:mpiga|wapiga|kupiga)\s+kura\b",
    r"\bkupiga\s+kura\b",
    r"\bkupigia\s+kura\b",
    r"\b(?:w?apiga|mpiga)\s+kura\b",
    r"\bkituo\s+cha\s+kupigia\s+kura\b",
    r"\bpolling\s+(?:stations?|centres?|centers?|days?|dates?)\b",
    r"\belection\s+(?:results?|day|date|petition|tally|fraud|rigging)\b",
    r"\bmatokeo\s+ya\s+(?:uchaguzi|urais|kura)\b",
    r"\bsupreme\s+court\s+petition\b",
    r"\bballot\s+(?:papers?|box(?:es)?|stuffing)\b",
    r"\bkaratasi\s+ya\s+kura\b",
    r"\bsanduku\s+la\s+kura\b",
    r"\bkura\s+za\s+(?:rais|urais|gavana|ubunge)\b",
    r"\bwizi\s+wa\s+kura\b",
)

# Weak signals, grouped. Two different groups are needed.
_WEAK: dict[str, re.Pattern[str]] = {
    "election": _rx(r"\belections?\b", r"\buchaguzi\b", r"\bby-?elections?\b"),
    "vote": _rx(
        r"\bvot(?:e|es|ed|ing|ers?)\b", r"\bballots?\b", r"\bkura\b", r"\bkupiga\b.{0,12}\bkura\b"
    ),
    "result": _rx(r"\bresults?\b", r"\bmatokeo\b", r"\btall(?:y|ies|ied|ying)\b", r"\bturnout\b"),
    "year": _rx(r"\b2027\b", r"\b2032\b"),
    "candidate": _rx(
        r"\bcandidates?\b",
        r"\baspirants?\b",
        r"\brunning\s+mate\b",
        r"\bmgombea\b",
        r"\bwagombea\b",
        r"\bkugombea\b",
    ),
    "office": _rx(
        r"\bkenya(?:n|ns)?\b",
        r"\bcount(?:y|ies)\b",
        r"\bgovernors?\b",
        r"\bsenators?\b",
        r"\bpresident(?:ial)?\b",
        r"\brais\b",
        r"\bgavana\b",
        r"\bMCAs?\b",
    ),
}
# Contexts where "election", "vote" or "kura" means something else. They block a weak-only
# match; a strong term (IEBC, Form 34A) still wins.
_NOT_ELECTORAL = _rx(
    r"\b(?:club|team|squad|captain|skipper|prefect|chess|rugby|football|soccer|netball|"
    r"basketball|athletics|sacco|chama|alumni|fraternity|sorority|church|choir|"
    r"homeowners?|residents?\s+association|student\s+council|class\s+rep(?:resentative)?|"
    r"ballon\s+d.or|player\s+of\s+the|poll\s+on\s+twitter|reality\s+show|big\s+brother|"
    r"best\s+(?:actor|song|album)|miss\s+kenya)\b",
    r"\b(?:nahodha|timu|klabu|mchezaji|kwaya|kanisa)\b",
    r"\b(?:lotter(?:y|ies)|raffle|jackpot|sweepstake|giveaway|bahati\s+nasibu|"
    r"bahati\s+na\s+sibu|kura\s+ya\s+bahati|droo|kuchora|draw\s+winner)\b",
    r"\b(?:pope|conclave|vatican)\b",
)

_FRAUD = _rx(
    r"\brigg?(?:ed|ing)?\b",
    r"\bfraud(?:ulent)?\b",
    r"\bstol(?:en|e)\b",
    r"\bsteal(?:ing)?\b",
    r"\bmanipulat\w*\b",
    r"\btamper\w*\b",
    r"\bhack(?:ed|ing)?\b",
    r"\bballot\s+stuffing\b",
    r"\bfake\s+(?:results?|forms?|form\s*34\w?|ballots?|votes?)\b",
    r"\bpre-?filled\b",
    r"\bserver\b",
    r"\bwizi\b",
    r"\bkuiba\w*\b",
    r"\bkuibiwa\b",
    r"\budanganyifu\b",
    r"\bchakachu\w*\b",
    r"\bkuchezea\b",
)
_RESULTS = _rx(
    r"\bresults?\b",
    r"\bmatokeo\b",
    r"\btall(?:y|ies|ied|ying)\b",
    r"\bturnout\b",
    r"\bform\s*-?\s*34\s*-?\s*[abc]\b",
    r"\bfomu\s*(?:ya\s*)?34\s*-?\s*[abc]\b",
    r"\bdeclared\b",
    r"\bwinners?\b",
    r"\b(?:has|have|had)\s+won\b",
    r"\bwon\s+(?:the\s+)?(?:presidency|election|seat)\b",
    r"\bwins?\b",
    r"\bameshinda\b",
    r"\balishinda\b",
    r"\bamechaguliwa\b",
    r"\bpolled\b",
    r"\b\d[\d,.]*\s*(?:million|m|k|%|percent|per\s*cent|asilimia)\b",
    r"\b\d[\d,.]*\s+votes\b",
    r"\bkura\s+\d",
    r"\bpetition\b",
    r"\bsupreme\s+court\b",
    r"\bnullif\w*\b",
)
_REGISTRATION = _rx(
    r"\bregist(?:er|ered|ration|ering)\b",
    r"\bvoter\s+(?:roll|cards?)\b",
    r"\bBVR\b",
    r"\busajili\b",
    r"\bkujiandikisha\b",
    r"\bkujisajili\b",
    r"\bkadi\s+ya\s+(?:mpiga|kupiga)\s+kura\b",
)
_DATES = _rx(
    r"\bdates?\b",
    r"\bdeadlines?\b",
    r"\bwhen\b",
    r"\bwill\s+be\s+held\b",
    r"\bscheduled\b",
    r"\bpolling\s+day\b",
    r"\belection\s+day\b",
    r"\bgazett\w*\b",
    r"\btarehe\b",
    r"\blini\b",
    r"\bsiku\s+ya\b",
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b",
    r"\b(?:januari|februari|machi|aprili|mei|juni|julai|agosti|septemba|oktoba|novemba|desemba)\b",
)
_CANDIDATES = _rx(
    r"\bcandidates?\b",
    r"\baspirants?\b",
    r"\brunning\s+mate\b",
    r"\bnominat\w*\b",
    r"\bclearance\b",
    r"\bcleared\s+to\s+(?:run|vie|contest)\b",
    r"\bmanifesto\b",
    r"\bticket\b",
    r"\bmgombea\b",
    r"\bwagombea\b",
    r"\bkugombea\b",
    r"\bkuwania\b",
)
_COURT = _rx(
    r"\bpetition\b",
    r"\bsupreme\s+court\b",
    r"\bhigh\s+court\b",
    r"\bcourt\s+of\s+appeal\b",
    r"\bruling\b",
    r"\bjudg(?:e)?ment\b",
    r"\bnullif\w*\b",
    r"\btribunal\b",
    r"\bmahakama\b",
    r"\bkesi\b",
    r"\buamuzi\b",
)
_LAW = _rx(
    r"\belections?\s+act\b",
    r"\belection\s+laws?\b",
    r"\b(?:amendment\s+)?bill\b",
    r"\bparliament\b",
    r"\bbunge\b",
    r"\bsheria\b",
    r"\bconstitution\b",
)


@dataclass(frozen=True)
class ElectionTopic:
    """What the detector found. ``kind`` is None when the text is not an election topic."""

    is_election: bool
    kind: str | None = None
    # HIGH: an unmistakable term or three weak groups. MEDIUM: two weak groups. NONE otherwise.
    confidence: str = "NONE"
    involves_court: bool = False
    involves_law: bool = False
    signals: tuple[str, ...] = field(default_factory=tuple)

    @property
    def strict(self) -> bool:
        """True when the claim is of a kind that needs an official source to decide."""
        return self.is_election and self.kind in {
            RESULTS,
            DATES_AND_PROCESS,
            REGISTRATION,
            ALLEGATION_OF_FRAUD,
        }


_NO_TOPIC = ElectionTopic(is_election=False)


def _classify(text: str) -> str:
    if _FRAUD.search(text):
        return ALLEGATION_OF_FRAUD
    if _RESULTS.search(text):
        return RESULTS
    if _REGISTRATION.search(text):
        return REGISTRATION
    if _DATES.search(text):
        return DATES_AND_PROCESS
    if _CANDIDATES.search(text):
        return CANDIDATES
    return OTHER


def detect_election_topic(text: str | None, language: str | None = None) -> ElectionTopic:
    """Decide whether ``text`` is about a Kenyan election and which kind of claim it is.

    ``language`` is an optional hint (``"en"``, ``"sw"``, ``"sheng"``). With ``"en"`` the bare
    Kiswahili word "kura" does not count as a voting signal.
    """
    if not text or not text.strip():
        return _NO_TOPIC
    sample = text[:4000]
    strong = _STRONG.findall(sample)
    groups = []
    for name, pattern in _WEAK.items():
        if name == "vote" and (language or "").lower() == "en":
            # Keep the English words, drop bare "kura".
            if not re.search(r"\bvot(?:e|es|ed|ing|ers?)\b|\bballots?\b", sample, _FLAGS):
                continue
        if pattern.search(sample):
            groups.append(name)

    if strong:
        is_election, confidence = True, "HIGH"
    else:
        # "office" (Kenya, county, president) only supports another signal; it is never
        # enough with a single other group, or "Kenyan club captain election" would pass.
        core = [g for g in groups if g != "office"]
        if _NOT_ELECTORAL.search(sample):
            return _NO_TOPIC
        if (
            len(core) >= 3
            or (len(core) >= 2 and "election" in core)
            or (len(core) >= 2 and "vote" in core)
        ):
            is_election, confidence = True, "HIGH" if len(core) >= 3 else "MEDIUM"
        elif len(core) == 1 and "office" in groups and core[0] in {"election", "vote"}:
            is_election, confidence = True, "MEDIUM"
        else:
            return _NO_TOPIC
        # Lone result/year/candidate words ("KCSE results 2027") never pass.
        if not ({"election", "vote"} & set(core)):
            return _NO_TOPIC

    kind = _classify(sample)
    return ElectionTopic(
        is_election=is_election,
        kind=kind,
        confidence=confidence,
        involves_court=bool(_COURT.search(sample)),
        involves_law=bool(_LAW.search(sample)),
        signals=tuple(
            dict.fromkeys([s.casefold() if isinstance(s, str) else s for s in strong] + groups)
        )[:8],
    )
