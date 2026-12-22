"""StudyPilot engine tests. Author: Aryanmouli Cherupalli."""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "desktop"))
from agent import blank_state, handle  # noqa: E402

NOW = datetime(2026, 12, 22, 9, 30)  # Tuesday


def run(state, command, now=NOW):
    return handle(state, command, now=now, mode="demo")


def seeded_state():
    state = blank_state()
    run(state, "note about biology: Photosynthesis is the process plants use "
               "to make food from sunlight and water")
    run(state, "note about biology: Mitochondria are the organelles that "
               "produce energy inside the cell")
    run(state, "note about biology: Chlorophyll is the green pigment that "
               "absorbs light for photosynthesis")
    run(state, "note about biology: Osmosis is the movement of water across "
               "a membrane from low to high concentration")
    run(state, "make flashcards")
    return state


def test_help_lists_commands():
    result = run(blank_state(), "help")
    assert "make flashcards" in result["reply"]
    assert "approvals" in result["reply"]


def test_add_note_with_topic():
    state = blank_state()
    result = run(state, "note about biology: Cells are the smallest unit of life")
    assert result["verified"]
    assert state["notes"][0]["topic"] == "biology"
    assert "Note 1 saved under biology" in result["reply"]


def test_add_note_default_topic_and_list():
    state = blank_state()
    run(state, "add note: Gravity is the force that pulls objects together")
    result = run(state, "my notes")
    assert "[general]" in result["reply"]
    assert "Gravity" in result["reply"]


def test_flashcards_from_definitions():
    state = seeded_state()
    assert len(state["cards"]) == 4
    fronts = [c["front"] for c in state["cards"]]
    assert "What is Photosynthesis?" in fronts
    assert all(c["kind"] == "definition" for c in state["cards"])


def test_flashcards_dedupe_on_second_run():
    state = seeded_state()
    result = run(state, "make flashcards")
    assert "Made 0 new flashcard(s)" in result["reply"]
    assert len(state["cards"]) == 4


def test_flashcards_cloze_card():
    state = blank_state()
    run(state, "add note: The mitochondria generate most of the chemical "
               "energy needed to power the cell")
    result = run(state, "make flashcards")
    assert "1 fill in the blank" in result["reply"]
    assert state["cards"][0]["kind"] == "cloze"
    assert "_____" in state["cards"][0]["front"]


def test_flashcards_no_notes_honest():
    result = run(blank_state(), "make flashcards")
    assert not result["verified"]
    assert "No notes yet" in result["reply"]


def test_flashcards_no_definitions_honest():
    state = blank_state()
    run(state, "add note: Remember to buy pens tomorrow")
    result = run(state, "make flashcards")
    assert "no definitional sentences" in result["reply"]
    assert len(state["cards"]) == 0


def test_due_cards_count():
    state = seeded_state()
    result = run(state, "due cards")
    assert "4 card(s) due now of 4 total" in result["reply"]


def test_review_shows_front_only():
    state = seeded_state()
    result = run(state, "review")
    assert "What is Photosynthesis?" in result["reply"]
    assert "make food from sunlight" not in result["reply"]


def test_review_answer_correct_schedules_one_day():
    state = seeded_state()
    run(state, "review")
    result = run(state, "answer: the process plants use to make food from sunlight and water")
    assert "Correct." in result["reply"]
    card = state["cards"][0]
    assert card["interval_days"] == 1
    assert datetime.fromisoformat(card["due"]) == NOW + timedelta(days=1)
    assert "Next card" in result["reply"]


def test_review_answer_wrong_returns_in_ten_minutes():
    state = seeded_state()
    run(state, "review")
    result = run(state, "answer: something about rocks and mountains")
    assert "Not quite." in result["reply"]
    card = state["cards"][0]
    assert card["lapses"] == 1
    assert card["ease"] == 2.3
    assert datetime.fromisoformat(card["due"]) == NOW + timedelta(minutes=10)


def test_srs_ladder_grows():
    state = seeded_state()
    card = state["cards"][0]
    now = NOW
    expected = [1, 3, 7, 16]
    for interval in expected:
        card["due"] = now.isoformat()
        # Review only this card by parking the others in the future.
        for other in state["cards"][1:]:
            other["due"] = (now + timedelta(days=90)).isoformat()
        run(state, "review", now=now)
        assert state["active_review"] == card["id"]
        run(state, "I knew it", now=now)
        assert card["interval_days"] == interval
        now = now + timedelta(days=interval)


def test_self_grade_forgot():
    state = seeded_state()
    run(state, "review")
    result = run(state, "I forgot")
    assert "back again in 10 minutes" in result["reply"]
    assert state["cards"][0]["reps"] == 0


def test_answer_with_nothing_waiting():
    result = run(seeded_state(), "answer: photosynthesis")
    assert not result["verified"]
    assert "Nothing is waiting" in result["reply"]


def test_quiz_multiple_choice_and_scoring():
    state = seeded_state()
    result = run(state, "quiz me on biology")
    assert "multiple choice" in result["reply"]
    assert "Question 1 of 4" in result["reply"]
    for _ in range(4):
        quiz = state["active_quiz"]
        letter = "ABCD"[quiz["questions"][quiz["index"]]["correct_index"]]
        result = run(state, f"answer {letter}")
    assert "Quiz finished: 4 of 4" in result["reply"]
    assert state["scores"][0]["correct"] == 4
    scores = run(state, "my scores")
    assert "Overall: 4 of 4" in scores["reply"]


def test_quiz_wrong_letter_grades():
    state = seeded_state()
    run(state, "quiz me")
    quiz = state["active_quiz"]
    wrong = "ABCD"[((quiz["questions"][0]["correct_index"] + 1) % 4)]
    result = run(state, f"answer {wrong}")
    assert "Not quite." in result["reply"]


def test_quiz_short_answer_fallback_under_four_cards():
    state = blank_state()
    run(state, "add note: Gravity is the force that pulls objects together")
    run(state, "make flashcards")
    result = run(state, "quiz me")
    assert "short answer" in result["reply"]
    result = run(state, "answer: the force that pulls objects together")
    assert "Quiz finished: 1 of 1" in result["reply"]


def test_quiz_no_cards_honest():
    result = run(blank_state(), "quiz me on chemistry")
    assert not result["verified"]
    assert "cannot quiz you on it honestly" in result["reply"]


def test_plan_in_days_rotates_and_revises():
    state = blank_state()
    result = run(state, "plan: exam in 10 days, topics algebra, biology, 60 minutes a day")
    plan = state["plan"]
    assert len(plan["sessions"]) == 10
    assert plan["sessions"][0]["topic"] == "algebra"
    assert plan["sessions"][1]["topic"] == "biology"
    assert plan["sessions"][-1]["kind"] == "revision"
    assert plan["sessions"][-2]["kind"] == "revision"
    assert "600 minutes total" in result["reply"]
    assert result["verified"]


def test_plan_exam_on_date_and_show_plan():
    state = blank_state()
    run(state, "plan: exam on 2027-01-15, topics algebra, biology")
    assert state["plan"]["exam_date"] == "2027-01-15"
    assert state["plan"]["minutes_per_day"] == 60
    result = run(state, "show plan")
    assert "2027-01-15" in result["reply"]


def test_plan_past_date_rejected():
    state = blank_state()
    result = run(state, "plan: exam on 2026-01-01, topics algebra")
    assert not result["verified"]
    assert state["plan"] is None


def test_focus_log_and_streak():
    state = blank_state()
    run(state, "start focus 25 minutes on algebra")
    result = run(state, "finish focus")
    assert "Focus logged: 25 minutes on algebra" in result["reply"]
    assert "streak 1 day(s)" in result["reply"]
    today = run(state, "focus today")
    assert "25 minute(s)" in today["reply"]
    streak = run(state, "study streak")
    assert "Study streak: 1 day(s)" in streak["reply"]


def test_focus_finish_without_start():
    result = run(blank_state(), "finish focus")
    assert not result["verified"]


def test_summarize_notes_cites_count():
    state = seeded_state()
    result = run(state, "summarize my notes")
    assert "Summary from your 4 note(s)" in result["reply"]
    assert "Nothing invented" in result["reply"]


def test_summarize_no_notes_honest():
    result = run(blank_state(), "summarize my notes")
    assert not result["verified"]
    assert "nothing to summarize honestly" in result["reply"]


def test_explain_from_notes_cites_source():
    state = seeded_state()
    result = run(state, "explain photosynthesis")
    assert "From your note on biology" in result["reply"]
    assert result["tool"] == "explain"


def test_explain_unknown_offline_honest():
    state = seeded_state()
    result = run(state, "explain quantum entanglement")
    assert result["tool"] == "demo"
    assert "will not invent" in result["reply"]


def test_memory_remember_view_clear():
    state = seeded_state()
    run(state, "remember my session length is 45 minutes")
    run(state, "remember my subject is biology")
    view = run(state, "what do you remember")
    assert "session length: 45 minutes" in view["reply"]
    assert "subject: biology" in view["reply"]
    cleared = run(state, "forget everything")
    assert cleared["verified"]
    assert state["preferences"] == {}
    assert len(state["notes"]) == 4  # notes untouched


def test_remembered_session_length_used_for_focus():
    state = blank_state()
    run(state, "remember my session length is 45 minutes")
    result = run(state, "start focus on algebra")
    assert "45 minutes on algebra" in result["reply"]


def test_reminder_tomorrow_at_9am():
    state = blank_state()
    result = run(state, "remind me tomorrow at 9am to review flashcards")
    item = state["reminders"][0]
    assert item["text"] == "review flashcards"
    assert item["due"] == "2026-12-23"
    assert item["time"] == "09:00"
    assert result["verified"]
    listed = run(state, "my reminders")
    assert "review flashcards (due 2026-12-23 at 09:00)" in listed["reply"]
    cancelled = run(state, "cancel reminder 1")
    assert "Closed reminder" in cancelled["reply"]


def test_followups_open_and_done():
    state = blank_state()
    run(state, "follow up on the biology chapter")
    listed = run(state, "my follow ups")
    assert "biology chapter" in listed["reply"]
    done = run(state, "done follow up 1")
    assert "Resolved follow up" in done["reply"]
    assert state["followups"][0]["status"] == "closed"


def test_delete_flashcards_needs_approval_then_approve():
    state = seeded_state()
    result = run(state, "delete all flashcards")
    assert result["tool"] == "approval_inbox"
    assert len(state["cards"]) == 4  # nothing deleted yet
    approval_id = state["approvals"][0]["id"]
    inbox = run(state, "approvals")
    assert "[high risk]" in inbox["reply"]
    approved = run(state, f"approve {approval_id}")
    assert "Deleted 4 flashcard(s)" in approved["reply"]
    assert len(state["cards"]) == 0
    assert len(state["notes"]) == 4


def test_clear_notes_reject_keeps_everything():
    state = seeded_state()
    run(state, "clear notes")
    approval_id = state["approvals"][0]["id"]
    result = run(state, f"reject {approval_id}")
    assert "Nothing was deleted" in result["reply"]
    assert len(state["notes"]) == 4


def test_approval_snooze_and_expiry():
    state = seeded_state()
    run(state, "delete all flashcards")
    approval_id = state["approvals"][0]["id"]
    snoozed = run(state, f"snooze {approval_id}")
    assert "48 more hours" in snoozed["reply"]
    later = NOW + timedelta(hours=49)
    result = run(state, f"approve {approval_id}", now=later)
    assert not result["verified"]
    assert state["approvals"][0]["status"] == "expired"
    assert len(state["cards"]) == 4


def test_approval_edit_changes_scope():
    state = seeded_state()
    run(state, "delete all flashcards")
    approval_id = state["approvals"][0]["id"]
    run(state, f"edit {approval_id} clear notes instead")
    assert state["approvals"][0]["action"] == "clear_notes"
    run(state, f"approve {approval_id}")
    assert len(state["notes"]) == 0
    assert len(state["cards"]) == 4


def test_briefing_covers_everything():
    state = seeded_state()
    run(state, "plan: exam in 10 days, topics algebra, biology, 60 minutes a day")
    run(state, "remind me today to review flashcards")
    run(state, "follow up on the biology chapter")
    run(state, "start focus 25 minutes on algebra")
    run(state, "finish focus")
    result = run(state, "briefing")
    assert "Flashcards due now: 4" in result["reply"]
    assert "Today's plan session: algebra" in result["reply"]
    assert "Reminders due: 1" in result["reply"]
    assert "Open follow ups: 1" in result["reply"]
    assert "Focus today: 25 minute(s)" in result["reply"]


def test_voice_honest_typed_fallback():
    result = run(blank_state(), "voice")
    assert "typed input" in result["reply"]


def test_demo_mode_labelled_and_no_invention():
    result = run(blank_state(), "what is the capital of France")
    assert result["tool"] == "demo"
    assert result["mode"] == "demo"
    assert "Offline demo mode" in result["reply"]


def test_gemini_text_used_when_provided():
    result = handle(blank_state(), "what is the capital of France",
                    now=NOW, gemini_text="Paris is the capital of France.",
                    mode="live")
    assert result["tool"] == "gemini"
    assert result["mode"] == "live"
    assert "Paris" in result["reply"]


def test_state_round_trip_json():
    import json
    state = seeded_state()
    run(state, "plan: exam in 5 days, topics algebra, 30 minutes a day")
    restored = json.loads(json.dumps(state))
    result = run(restored, "due cards")
    assert "4 card(s) due" in result["reply"]
