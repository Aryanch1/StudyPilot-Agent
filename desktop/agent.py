"""StudyPilot Agent engine.

A Jarvis like study assistant built by Aryanmouli Cherupalli. Plain
language commands in, a clear plan, real local tools (notes, flashcards
from your own notes, spaced repetition review, quizzes, exam study
plans, focus sessions, note summaries, explanations cited from your
notes), and a report back that is verified against stored state before
anything counts as done.

Safety first: deleting every flashcard or clearing all notes never
happens on the first ask. It goes to an approval inbox with a risk
label and a plain consequence line, and only an explicit approve
carries it out. Stale requests expire after 48 hours.

Gemini governs general questions when GEMINI_API_KEY is present in the
environment. With no key, or a key that does not work, the agent runs
in clearly labelled offline demo mode and every local study tool still
works. The key is never stored in code or in the state file.
"""

import json
import math
import os
import re
import urllib.request
from datetime import datetime, timedelta

HELP_TEXT = """StudyPilot commands (plain words work):
  add note: Photosynthesis is the process plants use to make food
  note about biology: Mitochondria are the powerhouse of the cell
  my notes | make flashcards | my flashcards | due cards
  review                shows the next due card, front only
  answer: <your answer> grades it and schedules the next review
  I knew it | I forgot  self grade the card on screen
  quiz me | quiz me on biology | answer B | my scores
  plan: exam in 10 days, topics algebra, biology, 60 minutes a day
  plan: exam on 2027-01-15, topics algebra, biology | show plan
  start focus 25 minutes on algebra | finish focus
  focus today | study streak
  summarize my notes | explain photosynthesis
  remember my session length is 45 minutes | remember my subject is biology
  what do you remember | forget everything
  remind me tomorrow at 9am to review flashcards | my reminders
  cancel reminder 1 | follow up on the biology chapter | my follow ups
  done follow up 1 | delete all flashcards (approval first)
  clear notes (approval first) | approvals | approve 1 | reject 1
  snooze 1 | briefing | voice | help"""

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "of", "to", "in", "on",
    "for", "and", "or", "that", "this", "it", "its", "with", "as", "by",
    "from", "at", "be", "been", "has", "have", "had", "which", "when",
    "where", "what", "who", "how", "into", "than", "then", "so", "such",
    "can", "will", "would", "there", "their", "they", "them", "these",
    "those", "also", "more", "most", "other", "some", "any", "each",
}

# SM-2 lite: good grades walk this ladder of day intervals, then grow
# by the card ease factor. A forgotten card comes back in 10 minutes.
INTERVAL_LADDER = [1, 3, 7, 16, 35, 75]


def blank_state():
    return {
        "preferences": {},
        "notes": [],
        "cards": [],
        "plan": None,
        "focus_sessions": [],
        "active_focus": None,
        "active_review": None,
        "active_quiz": None,
        "scores": [],
        "approvals": [],
        "reminders": [],
        "followups": [],
        "next_id": 1,
    }


def _next_id(state):
    value = state["next_id"]
    state["next_id"] += 1
    return value


def fmt(dt):
    return dt.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def keywords(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower())
            if w not in STOPWORDS and len(w) > 2]


def sentences_of(text):
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip().rstrip(".!?").strip() for p in parts if len(p.strip()) > 3]


# ---------------------------------------------------------------- notes

def add_note(state, topic, text):
    note = {"id": _next_id(state), "topic": topic or "general",
            "text": text.strip()}
    state["notes"].append(note)
    return note


# ------------------------------------------------------------ flashcards

DEFINITION_RE = re.compile(r"^(.{2,60}?)\s+(is|are|means)\s+(.+)$", re.IGNORECASE)
BAD_SUBJECT_STARTS = {"it", "this", "that", "there", "they", "he", "she",
                      "we", "you", "i", "one", "each", "both"}


def extract_cards(state, now):
    """Build definition and cloze cards from notes. Returns counts."""
    existing = {c["front"].strip().lower() for c in state["cards"]}
    created = {"definition": 0, "cloze": 0}
    definitions_found = 0
    for note in state["notes"]:
        for sentence in sentences_of(note["text"]):
            match = DEFINITION_RE.match(sentence)
            subject = None
            if match:
                subject = re.sub(r"^(the|a|an)\s+", "", match.group(1).strip(),
                                 flags=re.IGNORECASE)
                words = subject.split()
                if (len(words) > 6 or "," in subject
                        or words[0].lower() in BAD_SUBJECT_STARTS):
                    subject = None
            if subject:
                definitions_found += 1
                front = f"What is {subject}?"
                back = sentence
                kind = "definition"
            else:
                # Cloze: blank the longest technical looking term.
                candidates = [w for w in re.findall(r"[A-Za-z][a-zA-Z-]{7,}", sentence)
                              if w.lower() not in STOPWORDS]
                if len(sentence.split()) < 6 or not candidates:
                    continue
                term = max(candidates, key=len)
                front = re.sub(rf"\b{re.escape(term)}\b", "_____", sentence, count=1)
                front = f"Fill in the blank: {front}"
                back = term
                kind = "cloze"
            if front.strip().lower() in existing:
                continue
            existing.add(front.strip().lower())
            state["cards"].append({
                "id": _next_id(state), "front": front, "back": back,
                "topic": note["topic"], "kind": kind, "ease": 2.5,
                "interval_days": 0, "reps": 0, "lapses": 0,
                "due": now.isoformat(),
            })
            created[kind] += 1
    return created, definitions_found


def due_cards(state, now):
    return [c for c in state["cards"]
            if datetime.fromisoformat(c["due"]) <= now]


def grade_card(card, good, now):
    """SM-2 lite scheduling. Returns a plain description of the result."""
    if good:
        card["reps"] += 1
        if card["reps"] <= len(INTERVAL_LADDER):
            card["interval_days"] = INTERVAL_LADDER[card["reps"] - 1]
        else:
            card["interval_days"] = max(
                card["interval_days"] + 1,
                round(card["interval_days"] * card["ease"]))
        card["due"] = (now + timedelta(days=card["interval_days"])).isoformat()
        return f"next review in {card['interval_days']} day(s)"
    card["reps"] = 0
    card["lapses"] += 1
    card["interval_days"] = 0
    card["ease"] = max(1.3, round(card["ease"] - 0.2, 2))
    card["due"] = (now + timedelta(minutes=10)).isoformat()
    return "back again in 10 minutes, then the ladder restarts at 1 day"


def answer_matches(answer, back):
    """Keyword overlap grading: half the key terms must be present."""
    key_terms = set(keywords(back))
    if not key_terms:
        return answer.strip().lower() in back.lower()
    given = set(keywords(answer))
    # Also accept a term appearing inside a longer given word.
    hits = sum(1 for term in key_terms
               if term in given or any(term in word for word in given))
    return hits / len(key_terms) >= 0.5


# ------------------------------------------------------------------ quiz

def build_quiz(state, topic):
    pool = [c for c in state["cards"]
            if not topic or c["topic"].lower() == topic.lower()]
    if not pool:
        return None, pool
    questions = []
    distinct_backs = []
    for card in pool:
        if card["back"] not in distinct_backs:
            distinct_backs.append(card["back"])
    multiple_choice = len(pool) >= 4 and len(distinct_backs) >= 4
    for index, card in enumerate(pool[:5]):
        if multiple_choice:
            distractors = [b for b in distinct_backs if b != card["back"]]
            start = card["id"] % len(distractors)
            picked = [distractors[(start + i) % len(distractors)] for i in range(3)]
            options = picked[:]
            correct_index = (card["id"] + index) % 4
            options.insert(correct_index, card["back"])
            questions.append({"card_id": card["id"], "front": card["front"],
                              "options": options, "correct_index": correct_index,
                              "answer": card["back"]})
        else:
            questions.append({"card_id": card["id"], "front": card["front"],
                              "options": [], "correct_index": -1,
                              "answer": card["back"]})
    quiz = {"topic": topic or "all topics", "questions": questions,
            "index": 0, "correct": 0, "multiple_choice": multiple_choice}
    return quiz, pool


def quiz_question_text(quiz):
    question = quiz["questions"][quiz["index"]]
    lines = [f"Question {quiz['index'] + 1} of {len(quiz['questions'])}: "
             f"{question['front']}"]
    if question["options"]:
        for i, option in enumerate(question["options"]):
            lines.append(f"  {'ABCD'[i]}. {option}")
        lines.append("Reply answer A, B, C or D (or type the answer).")
    else:
        lines.append("Short answer mode: reply answer: <your answer>.")
    return "\n".join(lines)


# ------------------------------------------------------------------ plan

def build_plan(state, now, exam_date, topics, minutes):
    days = (exam_date - now.date()).days
    sessions = []
    for offset in range(days):
        day = now.date() + timedelta(days=offset)
        remaining = days - offset
        if remaining <= 2 and days > 2:
            topic = "Revision: " + ", ".join(topics)
            kind = "revision"
        elif days <= 2:
            topic = "Revision: " + ", ".join(topics)
            kind = "revision"
        else:
            topic = topics[offset % len(topics)]
            kind = "study"
        sessions.append({"date": day.isoformat(), "topic": topic,
                         "minutes": minutes, "kind": kind})
    plan = {"exam_date": exam_date.isoformat(), "topics": topics,
            "minutes_per_day": minutes, "sessions": sessions}
    state["plan"] = plan
    return plan


def plan_text(plan):
    lines = [f"Study plan for your exam on {plan['exam_date']} "
             f"({plan['minutes_per_day']} minutes a day, "
             f"{len(plan['sessions'])} session(s), "
             f"{sum(s['minutes'] for s in plan['sessions'])} minutes total):"]
    for session in plan["sessions"]:
        lines.append(f"  {session['date']}: {session['topic']} "
                     f"({session['minutes']} minutes, {session['kind']})")
    return "\n".join(lines)


# ----------------------------------------------------------------- focus

def focus_minutes_on(state, day_iso):
    return sum(s["minutes"] for s in state["focus_sessions"]
               if s["date"] == day_iso)


def study_streak(state, now):
    days = {s["date"] for s in state["focus_sessions"]}
    streak = 0
    cursor = now.date()
    if cursor.isoformat() not in days:
        cursor -= timedelta(days=1)
    while cursor.isoformat() in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


# ------------------------------------------------------------- summarize

def summarize_notes(state):
    sentences = []
    for note in state["notes"]:
        for sentence in sentences_of(note["text"]):
            sentences.append((note, sentence))
    if not sentences:
        return None
    frequency = {}
    for _note, sentence in sentences:
        for word in set(keywords(sentence)):
            frequency[word] = frequency.get(word, 0) + 1
    scored = []
    for position, (note, sentence) in enumerate(sentences):
        terms = keywords(sentence)
        score = (sum(frequency.get(t, 0) for t in terms)
                 / math.sqrt(max(len(terms), 1)))
        scored.append((score, position, note, sentence))
    top = sorted(scored, reverse=True)[:3]
    top.sort(key=lambda item: item[1])
    return top


def explain_term(state, term):
    lowered = term.lower()
    hits = []
    for note in state["notes"]:
        for sentence in sentences_of(note["text"]):
            if lowered in sentence.lower():
                hits.append(f"From your note on {note['topic']}: {sentence}.")
    for card in state["cards"]:
        if lowered in card["front"].lower() or lowered in card["back"].lower():
            hits.append(f"From your flashcard ({card['topic']}): {card['back']}")
    seen = []
    seen_text = set()
    for hit in hits:
        body = hit.split(": ", 1)[-1].strip().rstrip(".").lower()
        if body not in seen_text:
            seen_text.add(body)
            seen.append(hit)
    return seen[:3]


# -------------------------------------------------------------- approvals

def make_approval(state, now, action, command, risk, consequence):
    approval = {
        "id": _next_id(state), "action": action, "command": command,
        "risk": risk, "consequence": consequence, "status": "pending",
        "expires": (now + timedelta(hours=48)).isoformat(),
    }
    state["approvals"].append(approval)
    return approval


def briefing(state, now):
    today = now.date().isoformat()
    due = due_cards(state, now)
    lines = ["Daily study briefing",
             f"Flashcards due now: {len(due)} of {len(state['cards'])} total",
             f"Notes saved: {len(state['notes'])}"]
    plan = state["plan"]
    if plan:
        todays = [s for s in plan["sessions"] if s["date"] == today]
        upcoming = [s for s in plan["sessions"] if s["date"] > today]
        if todays:
            lines.append(f"Today's plan session: {todays[0]['topic']} "
                         f"({todays[0]['minutes']} minutes). Exam {plan['exam_date']}.")
        elif upcoming:
            lines.append(f"Next plan session: {upcoming[0]['date']}, "
                         f"{upcoming[0]['topic']}. Exam {plan['exam_date']}.")
        else:
            lines.append(f"Study plan finished. Exam was {plan['exam_date']}.")
    else:
        lines.append("No study plan yet. Try: plan: exam in 10 days, "
                     "topics algebra, biology, 60 minutes a day")
    reminders_due = [r for r in state["reminders"]
                     if not r["done"] and r["due"] <= today]
    lines.append(f"Reminders due: {len(reminders_due)}")
    lines += [f"  {r['id']}. {r['text']} (due {r['due']})" for r in reminders_due]
    open_followups = [f for f in state["followups"] if f["status"] == "open"]
    lines.append(f"Open follow ups: {len(open_followups)}")
    lines += [f"  {f['id']}. {f['text']}" for f in open_followups]
    pending = [a for a in state["approvals"] if a["status"] == "pending"]
    lines.append(f"Approvals waiting: {len(pending)}")
    lines.append(f"Focus today: {focus_minutes_on(state, today)} minute(s). "
                 f"Study streak: {study_streak(state, now)} day(s).")
    if state["scores"]:
        last = state["scores"][-1]
        lines.append(f"Last quiz: {last['correct']} of {last['total']} "
                     f"on {last['topic']}.")
    subject = state["preferences"].get("subject")
    if subject:
        lines.append(f"Remembered subject: {subject}")
    return "\n".join(lines)


def gemini_answer(question, preferences):
    """Return (mode, text). Demo mode never invents an answer."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return "demo", None
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    prompt = (
        "You are StudyPilot, a study assistant built by Aryanmouli Cherupalli. "
        "Explain in plain words a student can learn from, give one small "
        "example when it helps, never invent facts, and say clearly when "
        f"you are unsure. Preferences: {json.dumps(preferences)}\n\nUser: {question}"
    )
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
        return "live", payload["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return "demo", None


def handle(state, command, now=None, gemini_text=None, mode=None):
    now = now or datetime.now()
    text = command.strip()
    lowered = text.lower()
    for approval in state["approvals"]:
        if approval["status"] == "pending" and datetime.fromisoformat(approval["expires"]) < now:
            approval["status"] = "expired"

    def result(tool, reply, verified=True, plan=None, result_mode=None):
        return {
            "state": state, "tool": tool, "reply": reply,
            "verified": verified, "plan": plan or f"Use {tool}",
            "mode": result_mode or mode or ("live" if os.environ.get("GEMINI_API_KEY") else "demo"),
        }

    if not text or lowered in ("help", "commands", "?"):
        return result("help", HELP_TEXT)

    # ------------------------------------------------------ approval inbox
    match = re.match(r"(approve|reject|snooze)\s+(\d+)$", lowered)
    if match:
        approval = next((a for a in state["approvals"]
                         if a["id"] == int(match.group(2))), None)
        if not approval or approval["status"] != "pending":
            return result("approval_inbox",
                          "That request is not waiting anymore (it may have expired after 48 hours).",
                          verified=False)
        verb = match.group(1)
        if verb == "reject":
            approval["status"] = "rejected"
            return result("approval_inbox",
                          f"Rejected request {approval['id']}. Nothing was deleted. "
                          f"Verified: {len(state['cards'])} flashcard(s) and "
                          f"{len(state['notes'])} note(s) still saved.",
                          verified=approval["status"] == "rejected")
        if verb == "snooze":
            approval["expires"] = (now + timedelta(hours=48)).isoformat()
            return result("approval_inbox",
                          f"Snoozed request {approval['id']} for 48 more hours. Verified.",
                          verified=approval["status"] == "pending")
        approval["status"] = "approved"
        if approval["action"] == "delete_flashcards":
            removed = len(state["cards"])
            state["cards"] = []
            state["active_review"] = None
            state["active_quiz"] = None
            return result("approval_inbox",
                          f"Approved request {approval['id']}. Deleted {removed} "
                          f"flashcard(s). Verified: 0 flashcards remain. "
                          f"Your {len(state['notes'])} note(s) were not touched.",
                          verified=len(state["cards"]) == 0)
        removed = len(state["notes"])
        state["notes"] = []
        return result("approval_inbox",
                      f"Approved request {approval['id']}. Cleared {removed} "
                      f"note(s). Verified: 0 notes remain. Your "
                      f"{len(state['cards'])} flashcard(s) were not touched.",
                      verified=len(state["notes"]) == 0)
    match = re.match(r"edit\s+(\d+)\s+(.+)", text, re.IGNORECASE | re.DOTALL)
    if match:
        approval = next((a for a in state["approvals"]
                         if a["id"] == int(match.group(1))), None)
        if not approval or approval["status"] != "pending":
            return result("approval_inbox", "That request is not waiting anymore.",
                          verified=False)
        edited = match.group(2).strip()
        if "note" in edited.lower():
            approval["action"] = "clear_notes"
            approval["consequence"] = ("Edited by you: approving clears every saved "
                                       "note. Flashcards stay. This cannot be undone.")
        elif "flashcard" in edited.lower() or "deck" in edited.lower():
            approval["action"] = "delete_flashcards"
            approval["consequence"] = ("Edited by you: approving deletes every "
                                       "flashcard. Notes stay. This cannot be undone.")
        else:
            approval["consequence"] = (f"Edited by you: {edited}. Approving carries "
                                       "out the original request only.")
        approval["command"] = edited
        return result("approval_inbox",
                      f"Edited request {approval['id']}. It stays in the inbox "
                      f"until you approve or reject it. Verified.",
                      verified=approval["command"] == edited)
    if lowered in ("approvals", "approval inbox", "inbox"):
        pending = [a for a in state["approvals"] if a["status"] == "pending"]
        if not pending:
            return result("approval_inbox", "Approval inbox is empty. Nothing needs your yes.")
        rows = "\n".join(
            f"  Request {a['id']} [{a['risk']} risk] {a['consequence']} "
            f"Expires {fmt(datetime.fromisoformat(a['expires']))}. "
            f"Say approve {a['id']}, edit {a['id']} <safer scope>, "
            f"reject {a['id']}, or snooze {a['id']}."
            for a in pending)
        return result("approval_inbox", "Waiting for your yes:\n" + rows)

    # Destructive study actions are gated, never done on the first ask.
    if re.match(r"(delete|clear|remove)\s+(all\s+)?(the\s+)?(flashcards?|deck|cards?)\b", lowered):
        cards_before = len(state["cards"])
        approval = make_approval(
            state, now, "delete_flashcards", text, "high",
            f"Approving deletes all {len(state['cards'])} flashcard(s) and their "
            "review schedules. Your notes stay. This cannot be undone.")
        return result("approval_inbox",
                      f"That needs your yes first. Request {approval['id']} is in "
                      f"the approval inbox [high risk]. Nothing was deleted. "
                      f"Say approve {approval['id']} to delete every flashcard, "
                      f"or reject {approval['id']}.",
                      verified=any(a["id"] == approval["id"] and a["status"] == "pending"
                                   for a in state["approvals"])
                      and len(state["cards"]) == cards_before,
                      plan="Gate destructive delete behind approval")
    if re.match(r"(delete|clear|remove)\s+(all\s+)?(the\s+)?notes?\b", lowered):
        notes_before = len(state["notes"])
        approval = make_approval(
            state, now, "clear_notes", text, "high",
            f"Approving clears all {len(state['notes'])} saved note(s). "
            "Your flashcards stay. This cannot be undone.")
        return result("approval_inbox",
                      f"That needs your yes first. Request {approval['id']} is in "
                      f"the approval inbox [high risk]. Nothing was cleared. "
                      f"Say approve {approval['id']} to clear every note, "
                      f"or reject {approval['id']}.",
                      verified=any(a["id"] == approval["id"] and a["status"] == "pending"
                                   for a in state["approvals"])
                      and len(state["notes"]) == notes_before,
                      plan="Gate destructive clear behind approval")

    # ------------------------------------------------------------ memory
    if lowered in ("preferences", "memory", "what do you remember"):
        if not state["preferences"]:
            return result("memory", "No preferences saved yet. Try: remember my subject is biology")
        rows = "\n".join(f"  {k}: {v}" for k, v in sorted(state["preferences"].items()))
        return result("memory", "Saved preferences:\n" + rows)
    if lowered in ("forget everything", "forget preferences", "clear memory"):
        state["preferences"] = {}
        return result("memory",
                      "Preferences cleared. Verified: memory is empty. "
                      "Notes and flashcards were not touched.",
                      verified=state["preferences"] == {})
    match = re.match(r"remember (?:that )?(?:my )?(.+?) is (.+)", text, re.IGNORECASE)
    if match:
        key = match.group(1).strip().lower().replace("preferred ", "")
        value = match.group(2).strip().strip(".")
        state["preferences"][key] = value
        return result("memory", f"Saved: {key} is {value}. Verified in memory.",
                      verified=state["preferences"].get(key) == value)

    # -------------------------------------------------------------- notes
    match = re.match(r"(?:add\s+)?note(?:\s+about\s+(.+?))?\s*:\s*(.+)",
                     text, re.IGNORECASE | re.DOTALL)
    if match and match.group(2).strip():
        topic = (match.group(1) or state["preferences"].get("subject")
                 or "general").strip()
        note = add_note(state, topic, match.group(2))
        return result("notes",
                      f"Note {note['id']} saved under {note['topic']}. "
                      f"Verified: {len(state['notes'])} note(s) saved. "
                      "Say make flashcards when you are ready.",
                      verified=any(n["id"] == note["id"] for n in state["notes"]),
                      plan="Save the note with its topic, verify the count")
    if lowered in ("my notes", "show notes", "list notes", "notes"):
        if not state["notes"]:
            return result("notes", "No notes saved yet. Try: add note: "
                                   "Photosynthesis is the process plants use to make food")
        rows = "\n".join(f"  {n['id']}. [{n['topic']}] {n['text']}"
                         for n in state["notes"])
        return result("notes", f"Your notes ({len(state['notes'])}):\n" + rows)

    # --------------------------------------------------------- flashcards
    if lowered in ("make flashcards", "flashcards from my notes",
                   "create flashcards", "make cards", "generate flashcards"):
        if not state["notes"]:
            return result("flashcards",
                          "No notes yet, so there is nothing to turn into "
                          "flashcards. Add a note first, for example: add note: "
                          "Gravity is the force that pulls objects together",
                          verified=False,
                          plan="Check notes exist before building cards")
        before = len(state["cards"])
        created, definitions = extract_cards(state, now)
        made = created["definition"] + created["cloze"]
        verified = len(state["cards"]) == before + made
        if made == 0 and definitions == 0:
            return result("flashcards",
                          "I read your notes but found no definitional sentences "
                          "like 'X is ...' and no long key terms to blank out, so "
                          "no cards were made. Add a note with a clear definition "
                          "and try again.",
                          verified=verified,
                          plan="Extract definitions and cloze terms, dedupe, verify count")
        note_line = ("" if definitions else
                     " No definitional sentences were found, so these are "
                     "fill in the blank cards only.")
        return result("flashcards",
                      f"Made {made} new flashcard(s): {created['definition']} "
                      f"definition, {created['cloze']} fill in the blank. "
                      f"Verified: {len(state['cards'])} card(s) in your deck, "
                      f"all due for a first review.{note_line}",
                      verified=verified,
                      plan="Extract definitions and cloze terms, dedupe, verify count")
    if lowered in ("my flashcards", "show flashcards", "list flashcards", "flashcards"):
        if not state["cards"]:
            return result("flashcards", "No flashcards yet. Add notes, then say make flashcards.")
        rows = "\n".join(f"  {c['id']}. [{c['topic']}] {c['front']}"
                         for c in state["cards"])
        return result("flashcards", f"Your flashcards ({len(state['cards'])}):\n" + rows)
    if lowered in ("due cards", "cards due", "how many due", "due"):
        due = due_cards(state, now)
        if not state["cards"]:
            return result("review", "No flashcards yet. Add notes, then say make flashcards.")
        if not due:
            nxt = min(state["cards"], key=lambda c: c["due"])
            return result("review",
                          f"0 cards due now. Next card is due "
                          f"{fmt(datetime.fromisoformat(nxt['due']))}.")
        return result("review",
                      f"{len(due)} card(s) due now of {len(state['cards'])} total. "
                      "Say review to start.")

    # ------------------------------------------------------------- review
    if lowered in ("review", "review flashcards", "start review", "review cards"):
        due = due_cards(state, now)
        if not due:
            if not state["cards"]:
                return result("review", "No flashcards yet. Add notes, then say make flashcards.",
                              verified=False)
            nxt = min(state["cards"], key=lambda c: c["due"])
            return result("review",
                          f"Nothing due right now. Next card is due "
                          f"{fmt(datetime.fromisoformat(nxt['due']))}.")
        card = due[0]
        state["active_review"] = card["id"]
        return result("review",
                      f"Reviewing {len(due)} due card(s). Card {card['id']} "
                      f"[{card['topic']}]:\n{card['front']}\n"
                      "Reply answer: <your answer>, or I knew it / I forgot.",
                      verified=state["active_review"] == card["id"],
                      plan="Show the front only, grade on answer, schedule next review")

    def finish_review(good, graded_note):
        card = next((c for c in state["cards"]
                     if c["id"] == state["active_review"]), None)
        if not card:
            state["active_review"] = None
            return result("review", "That card is gone. Say review to pick up the next due card.",
                          verified=False)
        schedule = grade_card(card, good, now)
        state["active_review"] = None
        verdict = "Correct." if good else "Not quite."
        lines = [f"{verdict} {graded_note}",
                 f"Answer: {card['back']}",
                 f"Scheduled: {schedule} (ease {card['ease']}). "
                 f"Verified in your deck."]
        due = due_cards(state, now)
        if due:
            nxt = due[0]
            state["active_review"] = nxt["id"]
            lines.append(f"Next card {nxt['id']} [{nxt['topic']}]: {nxt['front']}")
        else:
            lines.append("Review queue clear for now. Well done.")
        return result("review", "\n".join(lines),
                      verified=datetime.fromisoformat(card["due"]) > now,
                      plan="Grade, apply SM-2 lite scheduling, verify due date")

    if lowered in ("i knew it", "i know it", "knew it", "i got it"):
        if state["active_review"] is None:
            return result("review", "No card is on screen. Say review first.", verified=False)
        return finish_review(True, "Self graded as known.")
    if lowered in ("i forgot", "forgot", "i don't know", "i dont know", "no idea"):
        if state["active_review"] is None:
            return result("review", "No card is on screen. Say review first.", verified=False)
        return finish_review(False, "Self graded as forgotten. It will come back soon.")

    # --------------------------------------------------------------- quiz
    match = re.match(r"quiz me(?:\s+on\s+(.+))?$", lowered)
    if match or lowered in ("quiz", "start quiz"):
        topic = match.group(1).strip() if match and match.group(1) else None
        quiz, pool = build_quiz(state, topic)
        if quiz is None:
            if topic:
                return result("quiz",
                              f"No flashcards on {topic} yet, so I cannot quiz you "
                              "on it honestly. Add notes about it and say make flashcards.",
                              verified=False)
            return result("quiz",
                          "No flashcards yet, so there is nothing to quiz you on. "
                          "Add notes, then say make flashcards.",
                          verified=False)
        state["active_quiz"] = quiz
        kind = ("multiple choice" if quiz["multiple_choice"]
                else "short answer, because fewer than 4 cards are available "
                     "for honest distractors")
        return result("quiz",
                      f"Quiz on {quiz['topic']}: {len(quiz['questions'])} question(s), "
                      f"{kind}.\n" + quiz_question_text(quiz),
                      verified=state["active_quiz"] is quiz,
                      plan="Build questions from your cards, distractors from other answers")
    if lowered in ("my scores", "scores", "progress", "my progress"):
        if not state["scores"]:
            return result("quiz", "No quiz scores yet. Say quiz me to take your first quiz.")
        rows = "\n".join(f"  {s['date']}: {s['correct']} of {s['total']} on {s['topic']}"
                         for s in state["scores"])
        total_correct = sum(s["correct"] for s in state["scores"])
        total_asked = sum(s["total"] for s in state["scores"])
        return result("quiz",
                      f"Quiz scores:\n{rows}\nOverall: {total_correct} of "
                      f"{total_asked} correct across {len(state['scores'])} quiz(zes).")

    # ------------------------------------------------------------- answer
    match = re.match(r"answer\s*:?\s*(.+)", text, re.IGNORECASE | re.DOTALL)
    if match:
        given = match.group(1).strip()
        if state["active_quiz"]:
            quiz = state["active_quiz"]
            question = quiz["questions"][quiz["index"]]
            if question["options"]:
                letter = given.strip().upper()
                if len(letter) == 1 and letter in "ABCD":
                    correct = "ABCD".index(letter) == question["correct_index"]
                else:
                    correct = answer_matches(given, question["answer"])
            else:
                correct = answer_matches(given, question["answer"])
            if correct:
                quiz["correct"] += 1
            verdict = "Correct." if correct else "Not quite."
            lines = [f"{verdict} Answer: {question['answer']}"]
            quiz["index"] += 1
            if quiz["index"] < len(quiz["questions"]):
                lines.append(quiz_question_text(quiz))
                return result("quiz", "\n".join(lines),
                              verified=state["active_quiz"]["index"] == quiz["index"],
                              plan="Grade the answer, advance the quiz, verify progress")
            score = {"id": _next_id(state), "topic": quiz["topic"],
                     "correct": quiz["correct"], "total": len(quiz["questions"]),
                     "date": now.date().isoformat()}
            state["scores"].append(score)
            state["active_quiz"] = None
            lines.append(f"Quiz finished: {score['correct']} of {score['total']} "
                         f"on {score['topic']}. Verified in your scores. "
                         "Say my scores any time.")
            return result("quiz", "\n".join(lines),
                          verified=any(s["id"] == score["id"] for s in state["scores"]),
                          plan="Grade the final answer, store the score, verify it")
        if state["active_review"] is not None:
            card = next((c for c in state["cards"]
                         if c["id"] == state["active_review"]), None)
            if not card:
                state["active_review"] = None
                return result("review", "That card is gone. Say review to continue.",
                              verified=False)
            good = answer_matches(given, card["back"])
            return finish_review(good, "Graded by keyword overlap with the card answer.")
        return result("answer",
                      "Nothing is waiting for an answer. Say review or quiz me first.",
                      verified=False)

    # --------------------------------------------------------------- plan
    if lowered in ("show plan", "my plan", "study plan", "plan"):
        if not state["plan"]:
            return result("plan", "No study plan yet. Try: plan: exam in 10 days, "
                                  "topics algebra, biology, 60 minutes a day")
        return result("plan", plan_text(state["plan"]))
    match = re.match(r"(?:make\s+)?(?:a\s+)?(?:study\s+)?plan\s*:?\s+(.+)",
                     text, re.IGNORECASE | re.DOTALL)
    if match and ("exam" in lowered or "topics" in lowered):
        body = match.group(1)
        exam_date = None
        date_match = re.search(r"exam\s+on\s+(\d{4}-\d{2}-\d{2})", body, re.IGNORECASE)
        in_days = re.search(r"exam\s+in\s+(\d+)\s+days?", body, re.IGNORECASE)
        if date_match:
            try:
                exam_date = datetime.fromisoformat(date_match.group(1)).date()
            except ValueError:
                exam_date = None
        elif in_days:
            exam_date = now.date() + timedelta(days=int(in_days.group(1)))
        if not exam_date or exam_date <= now.date():
            return result("plan",
                          "I need a future exam date. Try: plan: exam in 10 days, "
                          "topics algebra, biology, 60 minutes a day. Or: plan: "
                          "exam on 2027-01-15, topics algebra, biology",
                          verified=False)
        minutes_match = re.search(r"(\d+)\s*(?:minutes|min)\s*(?:a|per)?\s*day",
                                  body, re.IGNORECASE)
        if minutes_match:
            minutes = int(minutes_match.group(1))
        else:
            remembered = re.search(r"\d+", str(state["preferences"].get("session length", "")))
            minutes = int(remembered.group(0)) if remembered else 60
        topics = []
        topics_match = re.search(
            r"topics?\s*:?\s+(.+?)(?:,?\s*\d+\s*(?:minutes|min)\s*(?:a|per)?\s*day|$)",
            body, re.IGNORECASE | re.DOTALL)
        if topics_match:
            raw = topics_match.group(1)
            raw = re.sub(r"\bexam\s+(in\s+\d+\s+days?|on\s+\d{4}-\d{2}-\d{2})\b",
                         "", raw, flags=re.IGNORECASE)
            topics = [t.strip(" .") for t in re.split(r",|\band\b", raw)
                      if t.strip(" .")]
        if not topics:
            subject = state["preferences"].get("subject")
            topics = [subject] if subject else []
        if not topics:
            return result("plan",
                          "Tell me the topics too. Try: plan: exam in 10 days, "
                          "topics algebra, biology, 60 minutes a day",
                          verified=False)
        plan = build_plan(state, now, exam_date, topics, minutes)
        return result("plan",
                      plan_text(plan) + "\nSaved. Verified in your plan. "
                      "Say show plan any time, briefing shows today's session.",
                      verified=state["plan"] is plan
                      and len(plan["sessions"]) == (exam_date - now.date()).days,
                      plan="Spread topics to the exam, revision days last, verify session count")

    # -------------------------------------------------------------- focus
    match = re.match(r"start focus(?:\s+(\d+)\s*(?:minutes|min))?(?:\s+on\s+(.+))?$",
                     lowered)
    if match:
        minutes = int(match.group(1)) if match.group(1) else None
        if minutes is None:
            remembered = re.search(r"\d+", str(state["preferences"].get("session length", "")))
            minutes = int(remembered.group(0)) if remembered else 25
        topic = (match.group(2) or state["preferences"].get("subject")
                 or "general study").strip()
        state["active_focus"] = {"topic": topic, "minutes": minutes,
                                 "started": now.isoformat()}
        return result("focus",
                      f"Focus started: {minutes} minutes on {topic}. "
                      "Say finish focus when you are done and I will log it. Verified.",
                      verified=state["active_focus"]["topic"] == topic,
                      plan="Start a timed focus session on the named topic")
    match = re.match(r"finish focus(?:\s+(\d+)\s*(?:minutes|min))?$", lowered)
    if match or lowered in ("end focus", "done focus", "stop focus"):
        if not state["active_focus"]:
            return result("focus", "No focus session is running. Try: start focus 25 minutes on algebra",
                          verified=False)
        active = state["active_focus"]
        minutes = int(match.group(1)) if match and match.group(1) else active["minutes"]
        session = {"id": _next_id(state), "topic": active["topic"],
                   "minutes": minutes, "date": now.date().isoformat()}
        state["focus_sessions"].append(session)
        state["active_focus"] = None
        return result("focus",
                      f"Focus logged: {minutes} minutes on {session['topic']}. "
                      f"Verified: {focus_minutes_on(state, now.date().isoformat())} "
                      f"focus minute(s) today, streak {study_streak(state, now)} day(s).",
                      verified=any(s["id"] == session["id"]
                                   for s in state["focus_sessions"]),
                      plan="Log the finished session, verify today's total and streak")
    if lowered in ("focus today", "focus", "my focus"):
        today = now.date().isoformat()
        sessions = [s for s in state["focus_sessions"] if s["date"] == today]
        if not sessions:
            return result("focus", "No focus logged today yet. Try: start focus 25 minutes on algebra")
        rows = "\n".join(f"  {s['topic']}: {s['minutes']} minutes" for s in sessions)
        return result("focus",
                      f"Focus today: {focus_minutes_on(state, today)} minute(s) "
                      f"across {len(sessions)} session(s).\n" + rows)
    if lowered in ("study streak", "streak", "my streak"):
        streak = study_streak(state, now)
        total = sum(s["minutes"] for s in state["focus_sessions"])
        return result("focus",
                      f"Study streak: {streak} day(s). Total focus logged: "
                      f"{total} minute(s) across {len(state['focus_sessions'])} session(s).")

    # ---------------------------------------------------------- summarize
    if lowered in ("summarize my notes", "summarise my notes", "summarize notes",
                   "summarise notes", "summary of my notes"):
        if not state["notes"]:
            return result("summarize",
                          "No notes saved yet, so there is nothing to summarize honestly. "
                          "Add a note first.", verified=False)
        top = summarize_notes(state)
        lines = [f"Summary from your {len(state['notes'])} note(s), "
                 "top sentences by key term frequency:"]
        for _score, _pos, note, sentence in top:
            lines.append(f"  [{note['topic']}] {sentence}.")
        lines.append("Every line above is copied from your own notes. Nothing invented.")
        return result("summarize", "\n".join(lines),
                      plan="Rank note sentences by term frequency, cite the source notes")

    # ------------------------------------------------------------ explain
    match = re.match(r"explain\s+(.+)", text, re.IGNORECASE | re.DOTALL)
    if match:
        term = match.group(1).strip().strip("?.")
        term = re.sub(r"^(what is|the term)\s+", "", term, flags=re.IGNORECASE)
        hits = explain_term(state, term)
        if hits:
            return result("explain",
                          f"Here is what your own material says about {term}:\n"
                          + "\n".join(f"  {hit}" for hit in hits),
                          plan="Search notes and flashcards first, cite the source")
        if gemini_text:
            return result("gemini", gemini_text, result_mode="live")
        if mode is None:
            found_mode, found_text = gemini_answer(text, state["preferences"])
            if found_text:
                return result("gemini", found_text, result_mode="live")
            mode = found_mode
        return result("demo",
                      f"Offline demo mode: {term} is not in your notes or "
                      "flashcards, and no working Gemini key is available, so I "
                      "will not invent an explanation. Add a note about it, or "
                      "set GEMINI_API_KEY for live answers.",
                      result_mode="demo",
                      plan="Search local material first, honest offline fallback")

    # ---------------------------------------------------------- reminders
    if lowered in ("reminders", "list reminders", "my reminders"):
        open_items = [r for r in state["reminders"] if not r["done"]]
        if not open_items:
            return result("reminders", "No open reminders.")
        rows = "\n".join(
            f"  {r['id']}. {r['text']} (due {r['due']}"
            + (f" at {r['time']}" if r.get("time") else "") + ")"
            for r in open_items)
        return result("reminders", "Open reminders:\n" + rows)
    match = re.match(r"(?:done|complete|cancel|delete) reminder\s+(\d+)$", lowered)
    if match:
        item = next((r for r in state["reminders"]
                     if r["id"] == int(match.group(1))), None)
        if not item or item["done"]:
            return result("reminders", "No open reminder with that number.", verified=False)
        item["done"] = True
        remaining = sum(1 for r in state["reminders"] if not r["done"])
        return result("reminders",
                      f"Closed reminder: {item['text']}. Verified: {remaining} "
                      "open reminder(s) left.",
                      verified=item["done"])
    match = re.match(r"remind me\s+(.+)", text, re.IGNORECASE)
    if match:
        body = match.group(1).strip()
        due = now.date()
        in_days = re.search(r"\bin\s+(\d+)\s+days?\b", body.lower())
        if in_days:
            due = due + timedelta(days=int(in_days.group(1)))
            body = re.sub(r"\bin\s+\d+\s+days?\b", "", body, flags=re.I)
        elif "tomorrow" in body.lower():
            due = due + timedelta(days=1)
            body = re.sub(r"\btomorrow\b", "", body, flags=re.I)
        elif "next week" in body.lower():
            due = due + timedelta(days=7)
            body = re.sub(r"\bnext week\b", "", body, flags=re.I)
        elif "today" in body.lower():
            body = re.sub(r"\btoday\b", "", body, flags=re.I)
        else:
            for name, index in WEEKDAYS.items():
                if re.search(rf"\b{name}\b", body.lower()):
                    ahead = (index - now.weekday()) % 7 or 7
                    due = due + timedelta(days=ahead)
                    body = re.sub(rf"\b{name}\b", "", body, flags=re.I)
                    break
        time_label = None
        time_match = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
                               body, re.IGNORECASE)
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2) or 0)
            suffix = (time_match.group(3) or "").lower()
            if suffix == "pm" and hour < 12:
                hour += 12
            if suffix == "am" and hour == 12:
                hour = 0
            time_label = f"{hour:02d}:{minute:02d}"
            body = body[:time_match.start()] + body[time_match.end():]
        title = re.sub(r"\s+", " ", body).strip(" .")
        title = re.sub(r"^to\s+", "", title)
        if not title:
            return result("reminders",
                          "Tell me what to remind you about, for example: remind me "
                          "tomorrow at 9am to review flashcards", verified=False)
        item = {"id": _next_id(state), "text": title, "due": due.isoformat(),
                "time": time_label, "done": False}
        state["reminders"].append(item)
        when = item["due"] + (f" at {time_label}" if time_label else "")
        return result("reminders",
                      f"Reminder {item['id']} saved: {title} (due {when}). "
                      "Verified in your reminders.",
                      verified=any(r["id"] == item["id"] for r in state["reminders"]),
                      plan="Parse the day and time, save, verify")

    # ---------------------------------------------------------- follow ups
    if lowered in ("follow ups", "followups", "my follow ups", "open threads"):
        open_items = [f for f in state["followups"] if f["status"] == "open"]
        if not open_items:
            return result("followups", "No open follow ups. Every thread is closed.")
        rows = "\n".join(f"  {f['id']}. {f['text']}" for f in open_items)
        return result("followups", "Open follow ups:\n" + rows)
    match = re.match(r"(?:done|resolve|close) follow ?up\s+(.+)", text, re.IGNORECASE)
    if match:
        query = match.group(1).strip()
        for item in state["followups"]:
            if item["status"] == "open" and (query == str(item["id"])
                                             or query.lower() in item["text"].lower()):
                item["status"] = "closed"
                remaining = sum(1 for f in state["followups"] if f["status"] == "open")
                return result("followups",
                              f"Resolved follow up: {item['text']}. Verified: "
                              f"{remaining} still open.",
                              verified=item["status"] == "closed")
        return result("followups", "No open follow up matches that.", verified=False)
    match = re.match(r"follow up (?:on |with )?(.+)", text, re.IGNORECASE)
    if match:
        item = {"id": _next_id(state), "text": match.group(1).strip(), "status": "open"}
        state["followups"].append(item)
        return result("followups",
                      f"Tracking follow up {item['id']}: {item['text']}. It stays "
                      "open until you resolve it. Verified.",
                      verified=any(f["id"] == item["id"] for f in state["followups"]))

    if lowered in ("briefing", "daily briefing", "morning briefing"):
        return result("briefing", briefing(state, now),
                      plan="Gather due cards, plan, reminders, follow ups, streak")
    if lowered in ("voice", "voice input", "can you hear me"):
        return result("voice",
                      "Voice input and output use the platform speech tools where "
                      "they exist. On the web app the Voice and Speak buttons use "
                      "the browser speech tools when available. On this desktop "
                      "route typed input is the reliable path, so type your "
                      "command and I will carry it out exactly the same way.")

    if gemini_text:
        return result("gemini", gemini_text, result_mode="live")
    if mode is None:
        found_mode, found_text = gemini_answer(text, state["preferences"])
        if found_text:
            return result("gemini", found_text, result_mode="live")
        mode = found_mode
    return result(
        "demo",
        "Offline demo mode: no working Gemini key is available, so I will not "
        "invent an answer to that. Every local study tool still works. Try help, "
        "add note: ..., make flashcards, review, or quiz me. "
        "Set GEMINI_API_KEY for live answers.",
        result_mode="demo",
    )


def load_state(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle_file:
            state = json.load(handle_file)
        blank = blank_state()
        for key, value in blank.items():
            state.setdefault(key, value)
        return state
    return blank_state()


def save_state(path, state):
    with open(path, "w", encoding="utf-8") as handle_file:
        json.dump(state, handle_file, indent=2)
