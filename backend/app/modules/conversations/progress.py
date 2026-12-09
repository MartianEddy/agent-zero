"""Progress messages for a running WhatsApp case: pure functions, no database, no sending.

The caller reads the case (stage, counts, elapsed seconds), passes what was already sent, and
gets back the one message to send now, or nothing. Stage names are the investigation's own
status values. Counts come from the database; a stage update with no real count to report
is not sent, so nothing here is invented. No emojis.

Rules:
* one "started" message when the case is first seen running;
* at most two stage updates, each tied to the stage the case is in right now;
* at least ``min_gap`` seconds between any two progress messages;
* one "still working" message once the case has run longer than ``still_working_after``;
* nothing once the case has finished (the result push replaces it).
"""

from __future__ import annotations

from dataclasses import dataclass, field

MIN_GAP_SECONDS = 20.0
STILL_WORKING_AFTER_SECONDS = 75.0
MAX_STAGE_UPDATES = 2
TYPING_WINDOW_SECONDS = 25.0  # Meta dismisses the typing indicator after 25 seconds.

KIND_STARTED = "started"
KIND_STAGE = "stage"
KIND_STILL_WORKING = "still_working"

# Active investigation statuses (see ``InvestigationStatus``) and how we name them.
STAGE_LABELS_EN = {
    "RECEIVED": "Waiting in line",
    "PROCESSING": "Getting started",
    "ANALYZING": "Reading your claim",
    "RESEARCHING": "Searching for sources",
    "CORROBORATING": "Comparing what the sources say",
    "GENERATING_BRIEF": "Writing up the result",
}
STAGE_LABELS_SW = {
    "RECEIVED": "Inasubiri zamu",
    "PROCESSING": "Inaanza",
    "ANALYZING": "Inasoma dai lako",
    "RESEARCHING": "Inatafuta vyanzo",
    "CORROBORATING": "Inalinganisha vyanzo vinavyosema",
    "GENERATING_BRIEF": "Inaandika matokeo",
}
FINISHED_STAGES = frozenset({"COMPLETE", "NEEDS_REVIEW", "FAILED", "CANCELLED"})


@dataclass(frozen=True)
class CaseFacts:
    """What the database says about the case right now."""

    stage: str
    elapsed_seconds: float
    claims: int = 0
    sources_found: int = 0
    sources_read: int = 0

    @property
    def finished(self) -> bool:
        return self.stage in FINISHED_STAGES


@dataclass(frozen=True)
class ProgressState:
    """What was already sent for this case. Stored as JSON by the caller."""

    sent: tuple[str, ...] = ()
    last_sent_elapsed: float | None = None
    last_typing_elapsed: float | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "sent": list(self.sent),
            "last_sent_elapsed": self.last_sent_elapsed,
            "last_typing_elapsed": self.last_typing_elapsed,
        }

    @classmethod
    def from_json(cls, data: object) -> ProgressState:
        if not isinstance(data, dict):
            return cls()
        sent = data.get("sent")
        last = data.get("last_sent_elapsed")
        typing = data.get("last_typing_elapsed")
        return cls(
            sent=tuple(str(item) for item in sent) if isinstance(sent, list) else (),
            last_sent_elapsed=float(last) if isinstance(last, int | float) else None,
            last_typing_elapsed=float(typing) if isinstance(typing, int | float) else None,
        )

    def after_sending(self, key: str, elapsed: float) -> ProgressState:
        return ProgressState(
            sent=(*self.sent, key),
            last_sent_elapsed=elapsed,
            last_typing_elapsed=self.last_typing_elapsed,
        )

    def stage_updates(self) -> int:
        return sum(1 for key in self.sent if key.startswith(f"{KIND_STAGE}:"))


@dataclass(frozen=True)
class Update:
    kind: str
    key: str  # recorded in ProgressState.sent, so the same update is never sent twice
    text: str


@dataclass(frozen=True)
class Decision:
    update: Update | None = None
    show_typing: bool = False
    reasons: tuple[str, ...] = field(default_factory=tuple)


def pick_language(detected: str | None) -> str:
    """Map the language detector's output to the two variants we write."""
    return "sw" if detected in {"sw", "sheng"} else "en"


def stage_label(stage: str, language: str) -> str:
    labels = STAGE_LABELS_SW if language == "sw" else STAGE_LABELS_EN
    return labels.get(stage, "Inaendelea" if language == "sw" else "Still working")


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def started_text(*, language: str, claims: int, auto_result: bool) -> str:
    if language == "sw":
        tail = (
            "Nitakutumia matokeo hapa yakiwa tayari."
            if auto_result
            else "Jibu *RESULT* kuona matokeo yakiwa tayari."
        )
        return f"Nimeanza kuchunguza. Hii inaweza kuchukua dakika kadhaa. {tail}"
    tail = (
        "I will send the result here when it is ready."
        if auto_result
        else "Reply *RESULT* to see it when it is ready."
    )
    return f"Started. This can take a few minutes. {tail}"


def stage_text(facts: CaseFacts, language: str) -> tuple[str, str] | None:
    """The stage update for the case's current stage, or None when there is no real count."""
    stage = facts.stage
    sw = language == "sw"
    if stage == "ANALYZING" and facts.claims > 0:
        n = facts.claims
        if sw:
            return stage, f"Nimepata {n} {_plural(n, 'dai', 'madai')} la kuchunguza."
        return stage, f"Found {n} {_plural(n, 'claim', 'claims')} to check."
    if stage == "RESEARCHING" and facts.sources_found > 0:
        n = facts.sources_found
        if sw:
            return stage, f"Nimepata vyanzo {n}, sasa ninavisoma."
        return stage, f"Found {n} {_plural(n, 'source', 'sources')}, reading them now."
    if stage == "CORROBORATING" and facts.sources_read > 0:
        read, found = facts.sources_read, max(facts.sources_found, facts.sources_read)
        if sw:
            return stage, f"Nimesoma vyanzo {read} kati ya {found}, sasa ninalinganisha."
        return stage, (
            f"Read {read} of {found} {_plural(found, 'source', 'sources')}, "
            "now comparing what they say."
        )
    if stage == "GENERATING_BRIEF":
        if sw:
            return stage, "Ushahidi umekusanywa. Ninaandika matokeo."
        return stage, "Evidence gathered. Writing up the result."
    return None


def still_working_text(facts: CaseFacts, language: str) -> str:
    label = stage_label(facts.stage, language)
    counts = ""
    if facts.sources_found > 0:
        n = facts.sources_found
        counts = (
            f" Vyanzo vilivyopatikana: {n}."
            if language == "sw"
            else f" Sources found so far: {n}."
        )
    if language == "sw":
        return f"Bado ninaendelea. Hatua ya sasa: {label.lower()}.{counts}"
    return f"Still working. Current step: {label.lower()}.{counts}"


def _gap_ok(state: ProgressState, elapsed: float, min_gap: float) -> bool:
    return state.last_sent_elapsed is None or elapsed - state.last_sent_elapsed >= min_gap


def decide(
    facts: CaseFacts,
    state: ProgressState,
    *,
    language: str = "en",
    auto_result: bool = False,
    min_gap: float = MIN_GAP_SECONDS,
    still_working_after: float = STILL_WORKING_AFTER_SECONDS,
    max_stage_updates: int = MAX_STAGE_UPDATES,
) -> Decision:
    """What to send now for this case, and whether to show the typing indicator first."""
    language = pick_language(language) if language not in {"en", "sw"} else language
    if facts.finished:
        return Decision(reasons=("finished",))
    elapsed = facts.elapsed_seconds
    gap_ok = _gap_ok(state, elapsed, min_gap)
    started = KIND_STARTED in state.sent

    if not started:
        # The first message is never held back by spacing: there is nothing before it.
        text = started_text(language=language, claims=facts.claims, auto_result=auto_result)
        return Decision(Update(KIND_STARTED, KIND_STARTED, text))

    if gap_ok:
        if state.stage_updates() < max_stage_updates:
            staged = stage_text(facts, language)
            key = f"{KIND_STAGE}:{facts.stage}"
            if staged is not None and key not in state.sent:
                return Decision(Update(KIND_STAGE, key, staged[1]))
        if KIND_STILL_WORKING not in state.sent and elapsed >= still_working_after:
            return Decision(
                Update(KIND_STILL_WORKING, KIND_STILL_WORKING, still_working_text(facts, language))
            )

    return Decision(
        show_typing=_typing_due(facts, state, min_gap, still_working_after, max_stage_updates)
    )


def _typing_due(
    facts: CaseFacts,
    state: ProgressState,
    min_gap: float,
    still_working_after: float,
    max_stage_updates: int,
) -> bool:
    """Show typing only when we may send within the indicator's 25 seconds, and only once."""
    elapsed = facts.elapsed_seconds
    more_to_say = (
        state.stage_updates() < max_stage_updates or KIND_STILL_WORKING not in state.sent
    )
    if not more_to_say or KIND_STARTED not in state.sent:
        return False
    if (
        state.last_typing_elapsed is not None
        and elapsed - state.last_typing_elapsed < TYPING_WINDOW_SECONDS
    ):
        return False
    if state.last_sent_elapsed is None:
        return False
    next_allowed = state.last_sent_elapsed + min_gap
    return 0 <= next_allowed - elapsed <= TYPING_WINDOW_SECONDS or (
        KIND_STILL_WORKING not in state.sent
        and 0 <= still_working_after - elapsed <= TYPING_WINDOW_SECONDS
    )


def with_typing_sent(state: ProgressState, elapsed: float) -> ProgressState:
    return ProgressState(
        sent=state.sent,
        last_sent_elapsed=state.last_sent_elapsed,
        last_typing_elapsed=elapsed,
    )
