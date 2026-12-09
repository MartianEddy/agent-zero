"""A specific, honest reason for every result.

The stored verdict has five values, and one of them (INSUFFICIENT_EVIDENCE) used to cover very
different situations: nothing was found, the pages could not be read, only sources we cannot
vouch for were found, one credible outlet reported it, several outlets repeated one origin, or
credible sources disagree. Telling a person only "not enough evidence" is not an answer, and it
is the wrong answer when a credible outlet did report something.

``classify_outcome`` looks at the same signals the verdict policy used and says which situation
this is, in plain words, with what would settle it. It never changes the verdict. The stored
verdict stays authoritative; this only explains it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.investigations.verdict_policy import EvidenceSignal

CREDIBLE_TIERS = frozenset({"PRIMARY", "AUTHORITATIVE_REFERENCE", "REPUTABLE_REPORTING"})
OFFICIAL_TIERS = frozenset({"PRIMARY", "AUTHORITATIVE_REFERENCE"})

# Decided
CONFIRMED_OFFICIAL = "CONFIRMED_OFFICIAL"
CONFIRMED_BY_SEVERAL = "CONFIRMED_BY_SEVERAL"
REFUTED_OFFICIAL = "REFUTED_OFFICIAL"
REFUTED_BY_SEVERAL = "REFUTED_BY_SEVERAL"
PARTLY_TRUE = "PARTLY_TRUE"
OPINION = "OPINION"
# Undecided, and why
SINGLE_CREDIBLE_REPORT = "SINGLE_CREDIBLE_REPORT"
SINGLE_CREDIBLE_CHALLENGE = "SINGLE_CREDIBLE_CHALLENGE"
SAME_ORIGIN = "SAME_ORIGIN"
CONFLICTING = "CONFLICTING"
NO_RECOGNISED_SOURCES = "NO_RECOGNISED_SOURCES"
NOT_ADDRESSED = "NOT_ADDRESSED"
NO_SOURCES_FOUND = "NO_SOURCES_FOUND"
SOURCES_NOT_READ = "SOURCES_NOT_READ"


@dataclass(frozen=True)
class Outcome:
    code: str
    headline: str
    why: str
    next_step: str
    # True when the cause is on our side (a tool failed), not something about the claim.
    technical: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "headline": self.headline,
            "why": self.why,
            "next_step": self.next_step,
            "technical": self.technical,
        }


def _names(names: Sequence[str], limit: int = 3) -> str:
    unique = list(dict.fromkeys(n for n in names if n))
    if not unique:
        return "a credible source"
    shown = unique[:limit]
    text = ", ".join(shown[:-1]) + (" and " if len(shown) > 1 else "") + shown[-1]
    return text + (f" and {len(unique) - limit} more" if len(unique) > limit else "")


def classify_outcome(
    *,
    verdict: str,
    signals: Sequence[EvidenceSignal],
    retrieved_sources: int = 0,
    failed_sources: int = 0,
    support_names: Sequence[str] = (),
    challenge_names: Sequence[str] = (),
    support_domains: int = 0,
) -> Outcome:
    """Explain a result. ``support_domains`` is how many distinct sites backed the claim, so a
    single origin repeated by several outlets can be told apart from one lone report."""
    items = [s for s in signals if s.retrieved and s.stance in {"SUPPORTS", "CONTRADICTS"}]
    for_groups = {s.independence_group_id for s in items if s.stance == "SUPPORTS"}
    against_groups = {s.independence_group_id for s in items if s.stance == "CONTRADICTS"}
    credible_for = {
        s.independence_group_id
        for s in items
        if s.stance == "SUPPORTS" and s.source_tier in CREDIBLE_TIERS
    }
    credible_against = {
        s.independence_group_id
        for s in items
        if s.stance == "CONTRADICTS" and s.source_tier in CREDIBLE_TIERS
    }
    official_for = any(s.stance == "SUPPORTS" and s.source_tier in OFFICIAL_TIERS for s in items)
    official_against = any(
        s.stance == "CONTRADICTS" and s.source_tier in OFFICIAL_TIERS for s in items
    )

    if verdict == "NOT_VERIFIABLE":
        return Outcome(
            OPINION,
            "This is an opinion or a prediction",
            "It can't be checked as a fact, because no source can show it true or false.",
            "Send the specific fact inside it, such as a number, a date, or who did what.",
        )
    if verdict == "SUPPORTED":
        if official_for:
            return Outcome(
                CONFIRMED_OFFICIAL,
                "Confirmed by an official or reference source",
                f"{_names(support_names)} directly support it.",
                "You can rely on this, and you can open the sources to read the passages.",
            )
        return Outcome(
            CONFIRMED_BY_SEVERAL,
            "Confirmed by several independent sources",
            f"{_names(support_names)} report it independently of each other.",
            "Open the sources to read the passages before you share it.",
        )
    if verdict == "CONTRADICTED":
        if official_against:
            return Outcome(
                REFUTED_OFFICIAL,
                "Contradicted by an official or reference source",
                f"{_names(challenge_names)} directly contradict it.",
                "Don't share it as true. The sources show what is accurate.",
            )
        return Outcome(
            REFUTED_BY_SEVERAL,
            "Contradicted by several independent sources",
            f"{_names(challenge_names)} contradict it independently of each other.",
            "Open the sources to see what they say instead.",
        )
    if verdict == "PARTLY_TRUE":
        return Outcome(
            PARTLY_TRUE,
            "Partly true",
            "Reliable sources support some parts of this claim but not others.",
            "Read each part against its sources before you share it.",
        )

    # Undecided. Say exactly why, and what would settle it.
    if credible_for and credible_against:
        return Outcome(
            CONFLICTING,
            "Credible sources disagree",
            f"{_names(support_names)} support it, while {_names(challenge_names)} challenge it.",
            "Look for the original document or an official statement that settles it.",
        )
    if len(credible_for) == 1 and not credible_against:
        if support_domains >= 2:
            return Outcome(
                SAME_ORIGIN,
                "Reported by several outlets, but from one origin",
                f"{_names(support_names)} carry the same report, so it counts as one source. "
                "It hasn't been confirmed independently.",
                "Look for the original statement or a second, independent confirmation.",
            )
        return Outcome(
            SINGLE_CREDIBLE_REPORT,
            "Reported by one credible source, not yet confirmed",
            f"{_names(support_names)} reported it. I didn't find a second independent "
            "source or an official record.",
            "Treat it as reported, not confirmed. Check again later or look for the original.",
        )
    if len(credible_against) == 1 and not credible_for:
        return Outcome(
            SINGLE_CREDIBLE_CHALLENGE,
            "One credible source challenges it, not yet confirmed",
            f"{_names(challenge_names)} challenge it. I didn't find a second independent "
            "source or an official record.",
            "Don't share it as true. Look for a second source before calling it false.",
        )
    if (for_groups or against_groups) and not (credible_for or credible_against):
        return Outcome(
            NO_RECOGNISED_SOURCES,
            "Found pages, but none from sources I can vouch for",
            "The pages that mention this come from sites I haven't verified as reliable, "
            "so I can't count them.",
            "Send a link to a news outlet or an official source, if you have one.",
        )
    if retrieved_sources == 0 and failed_sources > 0:
        return Outcome(
            SOURCES_NOT_READ,
            "I found pages but couldn't read them",
            "Pages that might answer this were found, but they didn't open in the time I had, "
            "so nothing was checked. This is not a finding about the claim.",
            "Try again in a few minutes.",
            technical=True,
        )
    if retrieved_sources == 0:
        return Outcome(
            NO_SOURCES_FOUND,
            "I couldn't find reliable reporting on this",
            "I searched and found no source that discusses it directly. That doesn't make "
            "it false. It may be new, local, or worded differently.",
            "Add a date, a place or a name, or send the original message or link.",
        )
    return Outcome(
        NOT_ADDRESSED,
        "I read sources, but none address this directly",
        "The pages I could read were about related things, not this claim.",
        "Add a date, a place or a name to narrow it down.",
    )
