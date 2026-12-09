"""Progress wording and scheduling: pure functions, no database."""

import re

import pytest

from app.domain.investigation import InvestigationStatus
from app.modules.conversations import progress
from app.modules.conversations.progress import CaseFacts, ProgressState, decide


def facts(stage="RESEARCHING", elapsed=30.0, claims=1, found=0, read=0):
    return CaseFacts(
        stage=stage, elapsed_seconds=elapsed, claims=claims, sources_found=found, sources_read=read
    )


def sent(state, decision, elapsed):
    return state.after_sending(decision.update.key, elapsed)


def test_started_message_is_sent_once_and_is_honest_about_the_wait():
    first = decide(facts(elapsed=2), ProgressState(), language="en", auto_result=True)
    assert first.update.kind == "started"
    assert "few minutes" in first.update.text
    assert "send the result here" in first.update.text
    state = sent(ProgressState(), first, 2)
    assert decide(facts(elapsed=3), state).update is None


def test_started_message_tells_the_person_to_reply_result_when_auto_result_is_off():
    text = decide(facts(elapsed=1), ProgressState(), auto_result=False).update.text
    assert "Reply *RESULT*" in text


def test_stage_update_uses_the_real_count_and_waits_twenty_seconds():
    state = ProgressState().after_sending("started", 5.0)
    too_soon = decide(facts(elapsed=20, found=7), state)
    assert too_soon.update is None
    ready = decide(facts(elapsed=25, found=7), state)
    assert ready.update.text == "Found 7 sources, reading them now."
    assert decide(facts(elapsed=25, found=1), state).update.text.startswith("Found 1 source,")


def test_stage_count_changes_with_the_data_not_with_a_template():
    state = ProgressState().after_sending("started", 0.0)
    a = decide(facts(elapsed=40, found=3), state).update.text
    b = decide(facts(elapsed=40, found=12), state).update.text
    assert "3 sources" in a and "12 sources" in b


def test_no_stage_update_without_a_real_count():
    state = ProgressState().after_sending("started", 0.0)
    assert decide(facts(elapsed=40, found=0), state).update is None
    assert decide(facts(stage="CORROBORATING", elapsed=40, read=0), state).update is None


def test_at_most_two_stage_updates_then_only_still_working():
    state = ProgressState().after_sending("started", 0.0)
    d1 = decide(facts("ANALYZING", 22, claims=2), state)
    assert d1.update.text == "Found 2 claims to check."
    state = sent(state, d1, 22)
    d2 = decide(facts("RESEARCHING", 45, found=6), state)
    state = sent(state, d2, 45)
    assert state.stage_updates() == 2
    assert decide(facts("CORROBORATING", 70, found=6, read=5), state).update is None
    late = decide(facts("CORROBORATING", 80, found=6, read=5), state)
    assert late.update.kind == "still_working"
    state = sent(state, late, 80)
    assert decide(facts("GENERATING_BRIEF", 200, found=6, read=5), state).update is None


def test_same_stage_is_not_announced_twice():
    state = ProgressState().after_sending("started", 0.0)
    d = decide(facts(elapsed=30, found=4), state)
    state = sent(state, d, 30)
    assert decide(facts(elapsed=60, found=5), state).update is None


def test_still_working_after_75_seconds_names_the_stage_and_counts():
    state = ProgressState().after_sending("started", 0.0)
    assert decide(facts("PROCESSING", 74), state).update is None
    update = decide(facts("PROCESSING", 76, found=4), state).update
    assert update.kind == "still_working"
    assert "getting started" in update.text and "Sources found so far: 4." in update.text


def test_updates_never_closer_than_twenty_seconds():
    state = ProgressState().after_sending("started", 0.0)
    state = state.after_sending("stage:ANALYZING", 50.0)
    assert decide(facts("RESEARCHING", 69, found=3), state).update is None
    assert decide(facts("RESEARCHING", 70, found=3), state).update is not None


def test_nothing_is_sent_once_the_case_has_finished():
    for stage in ("COMPLETE", "FAILED", "NEEDS_REVIEW", "CANCELLED"):
        assert decide(facts(stage, 100), ProgressState()).update is None


def test_kiswahili_variants():
    state = ProgressState().after_sending("started", 0.0)
    assert decide(facts(elapsed=1), ProgressState(), language="sw").update.text.startswith(
        "Nimeanza kuchunguza"
    )
    assert decide(facts(elapsed=30, found=5), state, language="sw").update.text == (
        "Nimepata vyanzo 5, sasa ninavisoma."
    )
    assert "Bado ninaendelea" in decide(facts("PROCESSING", 80), state, language="sw").update.text
    assert progress.pick_language("sheng") == "sw"
    assert progress.pick_language("mixed") == "en"


def test_texts_have_no_emoji_and_every_active_stage_has_a_name():
    non_ascii = re.compile(r"[^\x00-\x7f]")
    texts = [
        progress.started_text(language=lang, claims=1, auto_result=auto)
        for lang in ("en", "sw")
        for auto in (True, False)
    ]
    for lang in ("en", "sw"):
        for stage in ("ANALYZING", "RESEARCHING", "CORROBORATING", "GENERATING_BRIEF"):
            update = progress.stage_text(facts(stage, 30, claims=2, found=4, read=3), lang)
            texts.append(update[1])
        texts.append(progress.still_working_text(facts(found=2), lang))
    assert not [t for t in texts if non_ascii.search(t)]
    active = {s.value for s in InvestigationStatus if s.value not in progress.FINISHED_STAGES}
    assert active <= set(progress.STAGE_LABELS_EN) and active <= set(progress.STAGE_LABELS_SW)


def test_typing_only_when_an_update_is_due_inside_the_indicator_window():
    state = ProgressState().after_sending("started", 10.0)
    assert decide(facts(elapsed=12), state).show_typing is True  # next update allowed at 30
    typed = progress.with_typing_sent(state, 12.0)
    assert decide(facts(elapsed=20), typed).show_typing is False  # one call per 25 seconds
    assert (
        decide(facts(elapsed=40, found=0), typed).show_typing is False
    )  # gap open, nothing to say


def test_state_round_trips_through_json_and_ignores_garbage():
    state = ProgressState(("started", "stage:ANALYZING"), 30.0, 12.0)
    assert ProgressState.from_json(state.to_json()) == state
    assert ProgressState.from_json("nonsense") == ProgressState()


@pytest.mark.parametrize("language", ["en", "sw"])
def test_decide_accepts_detector_labels(language):
    assert decide(facts(elapsed=1), ProgressState(), language=language).update is not None
