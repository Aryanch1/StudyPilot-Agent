# StudyPilot Agent

A Jarvis like study assistant that turns your own notes into flashcards, schedules spaced repetition reviews, quizzes you, plans your days to the exam, and tracks focus, all from plain language commands. Built by Aryanmouli Cherupalli.

Add a note, say "make flashcards", then "review" or "quiz me". StudyPilot plans the step, uses a real local tool, verifies the result against stored state, and reports back in plain words. Nothing is invented: summaries and explanations are built only from your notes and cards, with the source cited, and when your material does not cover a question it says so honestly.

Safety is part of the design. Deleting every flashcard or clearing all notes never happens on the first ask. It goes to an approval inbox with a risk label and a plain consequence line, and only an explicit approve carries it out. Stale requests expire after 48 hours.

## Who it helps

Students who already take notes but struggle to turn them into a study system. StudyPilot reads definition sentences in your notes ("Photosynthesis is ...") and builds question and answer cards, blanks key terms for fill in the blank cards, brings each card back at growing intervals (1, 3, 7, 16 days and beyond, sooner when you forget), quizzes you with distractors drawn from your other cards, spreads topics across the days before your exam with revision days at the end, and keeps your streak, reminders and follow ups in one morning briefing.

## How it works

1. Understand: the command is matched to one of the local study tools, or treated as a general question.
2. Plan: every reply shows the plan line, for example "Extract definitions and cloze terms, dedupe, verify count".
3. Use tools: notes, flashcards, review, quiz, plan, focus, summarize and explain run locally with no network needed.
4. Verify: mutating commands re-read stored state and include a verified line before anything counts as done. Card counts, due dates, scores and totals are checked against what is actually stored.
5. Report: plain words, honest limits. No definitional sentences means no definition cards, fewer than four cards means a short answer quiz instead of fake multiple choice, and an unknown term gets an honest offline answer instead of an invented one.

Gemini governs general questions when a key is present. With no key, or a key that does not work, StudyPilot runs in clearly labelled offline demo mode and every local study tool still works. The key lives only in the `GEMINI_API_KEY` environment variable on desktop, in device storage on mobile, or in the server environment for the web endpoint. It is never in code.

## Commands

| Command | What it does |
|---|---|
| `add note: Photosynthesis is the process plants use to make food` | Save a note, optionally `note about biology: ...` |
| `my notes` | List saved notes with topics |
| `make flashcards` | Definition cards plus fill in the blank cards from your notes, deduped |
| `due cards` | How many cards are due now, and when the next one lands |
| `review` | Next due card, front only |
| `answer: <your answer>` | Graded by keyword overlap, next review scheduled (SM-2 lite) |
| `I knew it` / `I forgot` | Self grade the card on screen |
| `quiz me` / `quiz me on biology` | Multiple choice from your cards, honest short answer under 4 cards |
| `answer B` | Grade a quiz question by letter or by typed answer |
| `my scores` | Quiz history and overall score |
| `plan: exam in 10 days, topics algebra, biology, 60 minutes a day` | Day by day sessions, topics rotating, revision days last |
| `plan: exam on 2027-01-15, topics algebra, biology` | Same, with a fixed exam date |
| `show plan` | The saved study plan |
| `start focus 25 minutes on algebra` / `finish focus` | Timed focus session, logged on finish |
| `focus today` / `study streak` | Today's focus minutes and your streak |
| `summarize my notes` | Top sentences by key term frequency, copied from your notes |
| `explain photosynthesis` | Searches your notes and flashcards first and cites them |
| `remember my session length is 45 minutes` | Preference memory, viewable and clearable |
| `remind me tomorrow at 9am to review flashcards` | Reminders with `my reminders` and `cancel reminder 1` |
| `follow up on the biology chapter` | Follow up tracking with `my follow ups` and `done follow up 1` |
| `delete all flashcards` / `clear notes` | Approval inbox first, nothing deleted on the first ask |
| `approvals` / `approve 1` / `edit 1 <scope>` / `reject 1` / `snooze 1` | Approval inbox, 48 hour expiry |
| `briefing` | Due cards, today's plan session, reminders, follow ups, streak |
| `voice` | Voice availability, with typed fallback |
| `help` | Every command with examples |

Voice input and output use the platform speech tools where available (the web app Voice and Speak buttons), with a typed fallback that says so plainly when voice is not available on the machine.

## Example session (real output)

From `examples/trial-session.txt`, a real 27 command run in offline demo mode:

```text
you> make flashcards
[offline demo mode] plan: Extract definitions and cloze terms, dedupe, verify count
Made 4 new flashcard(s): 4 definition, 0 fill in the blank. Verified: 4 card(s) in your deck, all due for a first review.

you> review
[offline demo mode] plan: Show the front only, grade on answer, schedule next review
Reviewing 4 due card(s). Card 5 [biology]:
What is Photosynthesis?
Reply answer: <your answer>, or I knew it / I forgot.

you> answer: the process plants use to make food from sunlight and water
[offline demo mode] plan: Grade, apply SM-2 lite scheduling, verify due date
Correct. Graded by keyword overlap with the card answer.
Answer: Photosynthesis is the process plants use to make food from sunlight and water
Scheduled: next review in 1 day(s) (ease 2.5). Verified in your deck.
Next card 6 [biology]: What is Mitochondria?

you> quiz me on biology
[offline demo mode] plan: Build questions from your cards, distractors from other answers
Quiz on biology: 4 question(s), multiple choice.
Question 1 of 4: What is Photosynthesis?
  A. Osmosis is the movement of water across a membrane from low to high concentration
  B. Photosynthesis is the process plants use to make food from sunlight and water
  C. Mitochondria are the organelles that produce energy inside the cell
  D. Chlorophyll is the green pigment that absorbs light for photosynthesis
Reply answer A, B, C or D (or type the answer).

you> delete all flashcards
[offline demo mode] plan: Gate destructive delete behind approval
That needs your yes first. Request 13 is in the approval inbox [high risk]. Nothing was deleted. Say approve 13 to delete every flashcard, or reject 13.
```

## Run on desktop (Windows exe)

The Windows exe is built by the GitHub Actions workflow in this repo (`.github/workflows/build-exe.yml`, PyInstaller on a Windows runner) and published to the `exe-v1.0.0` GitHub Release as `StudyPilot.exe`. Download it from the Releases page and double click it. No install needed. The exe is unsigned, so Windows SmartScreen may ask you to confirm the first time: choose More info, then Run anyway.

For live Gemini answers, set your free key as an environment variable before launching:

In PowerShell, set the GEMINI_API_KEY environment variable to your own key, then run `.\StudyPilot.exe` from the same window.

Without a key the app runs in clearly labelled offline demo mode and every local study tool works.

## Run the desktop agent from source (any OS)

Python 3.12, standard library only:

```bash
python desktop/cli.py "make flashcards"
python desktop/cli.py            # interactive, type help
python desktop/app.py            # desktop window
```

State lives in `~/studypilot-state.json` for the window, or `studypilot-state.json` beside the CLI. Set `STUDYPILOT_STATE` to choose the path.

## Run on mobile (Android APK and Expo)

The Android APK is built by the GitHub Actions workflow in this repo (`.github/workflows/build-apk.yml`, Expo prebuild plus Gradle) and published to the `apk-v1.0.0` GitHub Release as `StudyPilot.apk`. Download it from the Releases page and install it. The build is signed with a debug key, so Android may ask you to allow installing from your browser or files the first time.

Or run it with Expo:

```bash
npm install
npm start          # scan the QR code with Expo Go
npm run web        # web version
```

On mobile, paste your free Gemini key in the app to enable live answers. The key stays in device storage only. Without it, offline demo mode is labelled plainly and every local study tool works.

## Tests

```bash
pip install -r requirements.txt
python -m pytest tests/test_agent.py -q   # 41 tests
npm test                                   # 20 JavaScript engine tests
npm run typecheck
npm run lint
npx expo export --platform web
```

## Tech

Python standard library only for the desktop agent (no FastAPI, no third party runtime packages). Expo and React Native for mobile and web, with the same engine mirrored in JavaScript (`lib/engine.js`) so behaviour matches on every platform. Gemini 2.5 Flash governs general questions when a key is present.

## License

MIT License. Copyright (c) 2026 Aryanmouli Cherupalli.

Author: Aryanmouli Cherupalli.
