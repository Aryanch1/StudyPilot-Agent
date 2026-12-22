// StudyPilot engine tests (mobile and web). Author: Aryanmouli Cherupalli.
const test = require('node:test');
const assert = require('node:assert');
const { blankState, handle } = require('../lib/engine');

const NOW = new Date(2026, 11, 22, 9, 30, 0); // Tuesday Dec 22 2026
const run = (state, command, options) =>
  handle(state, command, { now: NOW, mode: 'demo', ...(options || {}) });

function seededState() {
  const state = blankState();
  run(state, 'note about biology: Photosynthesis is the process plants use to make food from sunlight and water');
  run(state, 'note about biology: Mitochondria are the organelles that produce energy inside the cell');
  run(state, 'note about biology: Chlorophyll is the green pigment that absorbs light for photosynthesis');
  run(state, 'note about biology: Osmosis is the movement of water across a membrane from low to high concentration');
  run(state, 'make flashcards');
  return state;
}

test('notes and flashcards from definitions, deduped', () => {
  const state = seededState();
  assert.strictEqual(state.notes.length, 4);
  assert.strictEqual(state.cards.length, 4);
  assert.ok(state.cards.some((c) => c.front === 'What is Photosynthesis?'));
  const again = run(state, 'make flashcards');
  assert.match(again.reply, /Made 0 new flashcard/);
  assert.strictEqual(state.cards.length, 4);
});

test('cloze card blanks a key term', () => {
  const state = blankState();
  run(state, 'add note: The mitochondria generate most of the chemical energy needed to power the cell');
  const result = run(state, 'make flashcards');
  assert.match(result.reply, /1 fill in the blank/);
  assert.ok(state.cards[0].front.includes('_____'));
});

test('no notes and no definitions are honest', () => {
  assert.match(run(blankState(), 'make flashcards').reply, /No notes yet/);
  const state = blankState();
  run(state, 'add note: Remember to buy pens tomorrow');
  assert.match(run(state, 'make flashcards').reply, /no definitional sentences/);
  assert.strictEqual(state.cards.length, 0);
});

test('review front only, correct answer schedules one day', () => {
  const state = seededState();
  const shown = run(state, 'review');
  assert.match(shown.reply, /What is Photosynthesis\?/);
  assert.ok(!shown.reply.includes('make food from sunlight'));
  const graded = run(state, 'answer: the process plants use to make food from sunlight and water');
  assert.match(graded.reply, /Correct\./);
  assert.strictEqual(state.cards[0].intervalDays, 1);
  assert.match(graded.reply, /Next card/);
});

test('forgotten card returns in ten minutes with lower ease', () => {
  const state = seededState();
  run(state, 'review');
  const result = run(state, 'I forgot');
  assert.match(result.reply, /back again in 10 minutes/);
  assert.strictEqual(state.cards[0].ease, 2.3);
  assert.strictEqual(state.cards[0].lapses, 1);
});

test('srs ladder grows 1, 3, 7, 16', () => {
  const state = seededState();
  const card = state.cards[0];
  let now = NOW;
  for (const interval of [1, 3, 7, 16]) {
    card.due = now.toISOString();
    state.cards.slice(1).forEach((other) => {
      other.due = new Date(now.getTime() + 90 * 86400000).toISOString();
    });
    handle(state, 'review', { now, mode: 'demo' });
    handle(state, 'I knew it', { now, mode: 'demo' });
    assert.strictEqual(card.intervalDays, interval);
    now = new Date(now.getTime() + interval * 86400000);
  }
});

test('quiz multiple choice grading and scores', () => {
  const state = seededState();
  const start = run(state, 'quiz me on biology');
  assert.match(start.reply, /multiple choice/);
  let result;
  for (let i = 0; i < 4; i += 1) {
    const quiz = state.activeQuiz;
    const letter = 'ABCD'[quiz.questions[quiz.index].correctIndex];
    result = run(state, `answer ${letter}`);
  }
  assert.match(result.reply, /Quiz finished: 4 of 4/);
  assert.match(run(state, 'my scores').reply, /Overall: 4 of 4/);
});

test('quiz short answer fallback under four cards', () => {
  const state = blankState();
  run(state, 'add note: Gravity is the force that pulls objects together');
  run(state, 'make flashcards');
  assert.match(run(state, 'quiz me').reply, /short answer/);
  assert.match(run(state, 'answer: the force that pulls objects together').reply,
    /Quiz finished: 1 of 1/);
});

test('study plan rotates topics with revision days', () => {
  const state = blankState();
  const result = run(state, 'plan: exam in 10 days, topics algebra, biology, 60 minutes a day');
  assert.strictEqual(state.plan.sessions.length, 10);
  assert.strictEqual(state.plan.sessions[0].topic, 'algebra');
  assert.strictEqual(state.plan.sessions[9].kind, 'revision');
  assert.match(result.reply, /600 minutes total/);
  assert.match(run(state, 'show plan').reply, /Study plan for your exam/);
});

test('plan with exam date', () => {
  const state = blankState();
  run(state, 'plan: exam on 2027-01-15, topics algebra, biology');
  assert.strictEqual(state.plan.examDate, '2027-01-15');
  assert.strictEqual(state.plan.minutesPerDay, 60);
});

test('focus log, today total and streak', () => {
  const state = blankState();
  run(state, 'start focus 25 minutes on algebra');
  assert.match(run(state, 'finish focus').reply, /Focus logged: 25 minutes on algebra/);
  assert.match(run(state, 'focus today').reply, /25 minute\(s\)/);
  assert.match(run(state, 'study streak').reply, /Study streak: 1 day\(s\)/);
});

test('summarize and explain cite local material', () => {
  const state = seededState();
  assert.match(run(state, 'summarize my notes').reply, /Summary from your 4 note\(s\)/);
  assert.match(run(state, 'explain photosynthesis').reply, /From your note on biology/);
  const unknown = run(state, 'explain quantum entanglement');
  assert.strictEqual(unknown.tool, 'demo');
  assert.match(unknown.reply, /will not invent/);
});

test('memory remember, view, clear keeps notes', () => {
  const state = seededState();
  run(state, 'remember my session length is 45 minutes');
  run(state, 'remember my subject is biology');
  assert.match(run(state, 'what do you remember').reply, /subject: biology/);
  run(state, 'forget everything');
  assert.deepStrictEqual(state.preferences, {});
  assert.strictEqual(state.notes.length, 4);
});

test('reminder tomorrow at 9am and cancel', () => {
  const state = blankState();
  run(state, 'remind me tomorrow at 9am to review flashcards');
  assert.strictEqual(state.reminders[0].text, 'review flashcards');
  assert.strictEqual(state.reminders[0].due, '2026-12-23');
  assert.strictEqual(state.reminders[0].time, '09:00');
  assert.match(run(state, 'cancel reminder 1').reply, /Closed reminder/);
});

test('follow ups open and done', () => {
  const state = blankState();
  run(state, 'follow up on the biology chapter');
  assert.match(run(state, 'my follow ups').reply, /biology chapter/);
  run(state, 'done follow up 1');
  assert.strictEqual(state.followups[0].status, 'closed');
});

test('delete flashcards gated by approval, approve deletes', () => {
  const state = seededState();
  const gated = run(state, 'delete all flashcards');
  assert.strictEqual(gated.tool, 'approval_inbox');
  assert.strictEqual(state.cards.length, 4);
  assert.match(run(state, 'approvals').reply, /\[high risk\]/);
  const id = state.approvals[0].id;
  assert.match(run(state, `approve ${id}`).reply, /Deleted 4 flashcard\(s\)/);
  assert.strictEqual(state.cards.length, 0);
  assert.strictEqual(state.notes.length, 4);
});

test('clear notes rejected keeps everything, expiry works', () => {
  const state = seededState();
  run(state, 'clear notes');
  const id = state.approvals[0].id;
  run(state, `reject ${id}`);
  assert.strictEqual(state.notes.length, 4);
  run(state, 'delete all flashcards');
  const secondId = state.approvals[1].id;
  const later = new Date(NOW.getTime() + 49 * 60 * 60 * 1000);
  const expired = handle(state, `approve ${secondId}`, { now: later, mode: 'demo' });
  assert.strictEqual(expired.verified, false);
  assert.strictEqual(state.cards.length, 4);
});

test('briefing covers due cards, plan, reminders, streak', () => {
  const state = seededState();
  run(state, 'plan: exam in 10 days, topics algebra, biology, 60 minutes a day');
  run(state, 'remind me today to review flashcards');
  run(state, 'start focus 25 minutes on algebra');
  run(state, 'finish focus');
  const result = run(state, 'briefing');
  assert.match(result.reply, /Flashcards due now: 4/);
  assert.match(result.reply, /Today's plan session: algebra/);
  assert.match(result.reply, /Reminders due: 1/);
  assert.match(result.reply, /Focus today: 25 minute\(s\)/);
});

test('demo mode labelled, gemini text used when provided', () => {
  const demo = run(blankState(), 'what is the capital of France');
  assert.strictEqual(demo.tool, 'demo');
  assert.match(demo.reply, /Offline demo mode/);
  const live = handle(blankState(), 'what is the capital of France', {
    now: NOW, geminiAnswer: 'Paris is the capital of France.', mode: 'live',
  });
  assert.strictEqual(live.tool, 'gemini');
  assert.match(live.reply, /Paris/);
});

test('voice honest typed fallback and help', () => {
  assert.match(run(blankState(), 'voice').reply, /[Tt]yped input/);
  assert.match(run(blankState(), 'help').reply, /make flashcards/);
});
