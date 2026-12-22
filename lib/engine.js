// StudyPilot Agent engine (mobile and web).
// Author: Aryanmouli Cherupalli. A Jarvis like study assistant: plain
// language commands in, a clear plan, real local tools (notes,
// flashcards from your own notes, spaced repetition review, quizzes,
// exam study plans, focus sessions, note summaries, explanations cited
// from your notes), verified against stored state before anything
// counts as done. Deleting every flashcard or clearing all notes goes
// to an approval inbox first. Gemini governs general questions when a
// key is present; otherwise clearly labelled offline demo mode.

const HELP_TEXT = `StudyPilot commands (plain words work):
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
  snooze 1 | briefing | voice | help`;

const WEEKDAYS = { monday: 1, tuesday: 2, wednesday: 3, thursday: 4, friday: 5, saturday: 6, sunday: 0 };

const STOPWORDS = new Set([
  'the', 'a', 'an', 'is', 'are', 'was', 'were', 'of', 'to', 'in', 'on',
  'for', 'and', 'or', 'that', 'this', 'it', 'its', 'with', 'as', 'by',
  'from', 'at', 'be', 'been', 'has', 'have', 'had', 'which', 'when',
  'where', 'what', 'who', 'how', 'into', 'than', 'then', 'so', 'such',
  'can', 'will', 'would', 'there', 'their', 'they', 'them', 'these',
  'those', 'also', 'more', 'most', 'other', 'some', 'any', 'each',
]);

// SM-2 lite: good grades walk this ladder of day intervals, then grow
// by the card ease factor. A forgotten card comes back in 10 minutes.
const INTERVAL_LADDER = [1, 3, 7, 16, 35, 75];

function blankState() {
  return {
    preferences: {},
    notes: [],
    cards: [],
    plan: null,
    focusSessions: [],
    activeFocus: null,
    activeReview: null,
    activeQuiz: null,
    scores: [],
    approvals: [],
    reminders: [],
    followups: [],
    nextId: 1,
  };
}

function nextId(state) {
  const value = state.nextId;
  state.nextId += 1;
  return value;
}

function pad(n) {
  return String(n).padStart(2, '0');
}

function isoDate(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function isoDateTime(d) {
  return `${isoDate(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function addDays(d, days) {
  const copy = new Date(d);
  copy.setDate(copy.getDate() + days);
  return copy;
}

function fmt(d) {
  const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  let hour = d.getHours();
  const suffix = hour >= 12 ? 'PM' : 'AM';
  hour = hour % 12 || 12;
  return `${days[d.getDay()]} ${months[d.getMonth()]} ${d.getDate()}, ${hour}:${pad(d.getMinutes())} ${suffix}`;
}

function keywords(text) {
  return (text.toLowerCase().match(/[a-z0-9]+/g) || [])
    .filter((w) => !STOPWORDS.has(w) && w.length > 2);
}

function sentencesOf(text) {
  return text.trim().split(/(?<=[.!?])\s+/)
    .map((p) => p.trim().replace(/[.!?]+$/, '').trim())
    .filter((p) => p.length > 3);
}

function addNote(state, topic, text) {
  const note = { id: nextId(state), topic: topic || 'general', text: text.trim() };
  state.notes.push(note);
  return note;
}

const DEFINITION_RE = /^(.{2,60}?)\s+(is|are|means)\s+(.+)$/i;
const BAD_SUBJECT_STARTS = new Set(['it', 'this', 'that', 'there', 'they', 'he', 'she', 'we', 'you', 'i', 'one', 'each', 'both']);

function extractCards(state, now) {
  const existing = new Set(state.cards.map((c) => c.front.trim().toLowerCase()));
  const created = { definition: 0, cloze: 0 };
  let definitionsFound = 0;
  for (const note of state.notes) {
    for (const sentence of sentencesOf(note.text)) {
      const match = sentence.match(DEFINITION_RE);
      let subject = null;
      if (match) {
        subject = match[1].trim().replace(/^(the|a|an)\s+/i, '');
        const words = subject.split(/\s+/);
        if (words.length > 6 || subject.includes(',') || BAD_SUBJECT_STARTS.has(words[0].toLowerCase())) {
          subject = null;
        }
      }
      let front;
      let back;
      let kind;
      if (subject) {
        definitionsFound += 1;
        front = `What is ${subject}?`;
        back = sentence;
        kind = 'definition';
      } else {
        const candidates = (sentence.match(/[A-Za-z][a-zA-Z-]{7,}/g) || [])
          .filter((w) => !STOPWORDS.has(w.toLowerCase()));
        if (sentence.split(/\s+/).length < 6 || !candidates.length) continue;
        const term = candidates.reduce((a, b) => (b.length > a.length ? b : a));
        const blanked = sentence.replace(new RegExp(`\\b${term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`), '_____');
        front = `Fill in the blank: ${blanked}`;
        back = term;
        kind = 'cloze';
      }
      if (existing.has(front.trim().toLowerCase())) continue;
      existing.add(front.trim().toLowerCase());
      state.cards.push({
        id: nextId(state), front, back, topic: note.topic, kind,
        ease: 2.5, intervalDays: 0, reps: 0, lapses: 0, due: isoDateTime(now),
      });
      created[kind] += 1;
    }
  }
  return { created, definitionsFound };
}

function dueCards(state, now) {
  return state.cards.filter((c) => new Date(c.due) <= now);
}

function gradeCard(card, good, now) {
  if (good) {
    card.reps += 1;
    if (card.reps <= INTERVAL_LADDER.length) {
      card.intervalDays = INTERVAL_LADDER[card.reps - 1];
    } else {
      card.intervalDays = Math.max(card.intervalDays + 1, Math.round(card.intervalDays * card.ease));
    }
    card.due = isoDateTime(addDays(now, card.intervalDays));
    return `next review in ${card.intervalDays} day(s)`;
  }
  card.reps = 0;
  card.lapses += 1;
  card.intervalDays = 0;
  card.ease = Math.max(1.3, Math.round((card.ease - 0.2) * 100) / 100);
  card.due = isoDateTime(new Date(now.getTime() + 10 * 60 * 1000));
  return 'back again in 10 minutes, then the ladder restarts at 1 day';
}

function answerMatches(answer, back) {
  const keyTerms = new Set(keywords(back));
  if (!keyTerms.size) return back.toLowerCase().includes(answer.trim().toLowerCase());
  const given = new Set(keywords(answer));
  let hits = 0;
  for (const term of keyTerms) {
    if (given.has(term) || [...given].some((word) => word.includes(term))) hits += 1;
  }
  return hits / keyTerms.size >= 0.5;
}

function buildQuiz(state, topic) {
  const pool = state.cards.filter((c) => !topic || c.topic.toLowerCase() === topic.toLowerCase());
  if (!pool.length) return { quiz: null, pool };
  const distinctBacks = [];
  for (const card of pool) {
    if (!distinctBacks.includes(card.back)) distinctBacks.push(card.back);
  }
  const multipleChoice = pool.length >= 4 && distinctBacks.length >= 4;
  const questions = pool.slice(0, 5).map((card, index) => {
    if (multipleChoice) {
      const distractors = distinctBacks.filter((b) => b !== card.back);
      const start = card.id % distractors.length;
      const options = [0, 1, 2].map((i) => distractors[(start + i) % distractors.length]);
      const correctIndex = (card.id + index) % 4;
      options.splice(correctIndex, 0, card.back);
      return { cardId: card.id, front: card.front, options, correctIndex, answer: card.back };
    }
    return { cardId: card.id, front: card.front, options: [], correctIndex: -1, answer: card.back };
  });
  const quiz = { topic: topic || 'all topics', questions, index: 0, correct: 0, multipleChoice };
  return { quiz, pool };
}

function quizQuestionText(quiz) {
  const question = quiz.questions[quiz.index];
  const lines = [`Question ${quiz.index + 1} of ${quiz.questions.length}: ${question.front}`];
  if (question.options.length) {
    question.options.forEach((option, i) => lines.push(`  ${'ABCD'[i]}. ${option}`));
    lines.push('Reply answer A, B, C or D (or type the answer).');
  } else {
    lines.push('Short answer mode: reply answer: <your answer>.');
  }
  return lines.join('\n');
}

function buildPlan(state, now, examDate, topics, minutes) {
  const days = Math.round((new Date(`${isoDate(examDate)}T00:00:00`)
    - new Date(`${isoDate(now)}T00:00:00`)) / 86400000);
  const sessions = [];
  for (let offset = 0; offset < days; offset += 1) {
    const day = addDays(now, offset);
    const remaining = days - offset;
    let topic;
    let kind;
    if ((remaining <= 2 && days > 2) || days <= 2) {
      topic = `Revision: ${topics.join(', ')}`;
      kind = 'revision';
    } else {
      topic = topics[offset % topics.length];
      kind = 'study';
    }
    sessions.push({ date: isoDate(day), topic, minutes, kind });
  }
  const plan = { examDate: isoDate(examDate), topics, minutesPerDay: minutes, sessions };
  state.plan = plan;
  return plan;
}

function planText(plan) {
  const total = plan.sessions.reduce((sum, s) => sum + s.minutes, 0);
  const lines = [`Study plan for your exam on ${plan.examDate} (${plan.minutesPerDay} minutes a day, ${plan.sessions.length} session(s), ${total} minutes total):`];
  for (const session of plan.sessions) {
    lines.push(`  ${session.date}: ${session.topic} (${session.minutes} minutes, ${session.kind})`);
  }
  return lines.join('\n');
}

function focusMinutesOn(state, dayIso) {
  return state.focusSessions.filter((s) => s.date === dayIso)
    .reduce((sum, s) => sum + s.minutes, 0);
}

function studyStreak(state, now) {
  const days = new Set(state.focusSessions.map((s) => s.date));
  let streak = 0;
  let cursor = new Date(now);
  if (!days.has(isoDate(cursor))) cursor = addDays(cursor, -1);
  while (days.has(isoDate(cursor))) {
    streak += 1;
    cursor = addDays(cursor, -1);
  }
  return streak;
}

function summarizeNotes(state) {
  const sentences = [];
  for (const note of state.notes) {
    for (const sentence of sentencesOf(note.text)) sentences.push({ note, sentence });
  }
  if (!sentences.length) return null;
  const frequency = {};
  for (const { sentence } of sentences) {
    for (const word of new Set(keywords(sentence))) {
      frequency[word] = (frequency[word] || 0) + 1;
    }
  }
  const scored = sentences.map(({ note, sentence }, position) => {
    const terms = keywords(sentence);
    const score = terms.reduce((sum, t) => sum + (frequency[t] || 0), 0)
      / Math.sqrt(Math.max(terms.length, 1));
    return { score, position, note, sentence };
  });
  const top = [...scored].sort((a, b) => b.score - a.score).slice(0, 3);
  top.sort((a, b) => a.position - b.position);
  return top;
}

function explainTerm(state, term) {
  const lowered = term.toLowerCase();
  const hits = [];
  for (const note of state.notes) {
    for (const sentence of sentencesOf(note.text)) {
      if (sentence.toLowerCase().includes(lowered)) {
        hits.push(`From your note on ${note.topic}: ${sentence}.`);
      }
    }
  }
  for (const card of state.cards) {
    if (card.front.toLowerCase().includes(lowered) || card.back.toLowerCase().includes(lowered)) {
      hits.push(`From your flashcard (${card.topic}): ${card.back}`);
    }
  }
  const seenText = new Set();
  return hits.filter((hit) => {
    const body = hit.split(': ').slice(1).join(': ').trim().replace(/\.$/, '').toLowerCase();
    if (seenText.has(body)) return false;
    seenText.add(body);
    return true;
  }).slice(0, 3);
}

function makeApproval(state, now, action, command, risk, consequence) {
  const approval = {
    id: nextId(state), action, command, risk, consequence,
    status: 'pending',
    expires: isoDateTime(new Date(now.getTime() + 48 * 60 * 60 * 1000)),
  };
  state.approvals.push(approval);
  return approval;
}

function briefing(state, now) {
  const today = isoDate(now);
  const due = dueCards(state, now);
  const lines = ['Daily study briefing',
    `Flashcards due now: ${due.length} of ${state.cards.length} total`,
    `Notes saved: ${state.notes.length}`];
  const plan = state.plan;
  if (plan) {
    const todays = plan.sessions.filter((s) => s.date === today);
    const upcoming = plan.sessions.filter((s) => s.date > today);
    if (todays.length) {
      lines.push(`Today's plan session: ${todays[0].topic} (${todays[0].minutes} minutes). Exam ${plan.examDate}.`);
    } else if (upcoming.length) {
      lines.push(`Next plan session: ${upcoming[0].date}, ${upcoming[0].topic}. Exam ${plan.examDate}.`);
    } else {
      lines.push(`Study plan finished. Exam was ${plan.examDate}.`);
    }
  } else {
    lines.push('No study plan yet. Try: plan: exam in 10 days, topics algebra, biology, 60 minutes a day');
  }
  const remindersDue = state.reminders.filter((r) => !r.done && r.due <= today);
  lines.push(`Reminders due: ${remindersDue.length}`);
  remindersDue.forEach((r) => lines.push(`  ${r.id}. ${r.text} (due ${r.due})`));
  const openFollowups = state.followups.filter((f) => f.status === 'open');
  lines.push(`Open follow ups: ${openFollowups.length}`);
  openFollowups.forEach((f) => lines.push(`  ${f.id}. ${f.text}`));
  const pending = state.approvals.filter((a) => a.status === 'pending');
  lines.push(`Approvals waiting: ${pending.length}`);
  lines.push(`Focus today: ${focusMinutesOn(state, today)} minute(s). Study streak: ${studyStreak(state, now)} day(s).`);
  if (state.scores.length) {
    const last = state.scores[state.scores.length - 1];
    lines.push(`Last quiz: ${last.correct} of ${last.total} on ${last.topic}.`);
  }
  if (state.preferences.subject) lines.push(`Remembered subject: ${state.preferences.subject}`);
  return lines.join('\n');
}

function handle(state, command, options = {}) {
  const now = options.now || new Date();
  const geminiText = options.geminiAnswer || null;
  const mode = options.mode;
  const text = command.trim();
  const lowered = text.toLowerCase();
  for (const approval of state.approvals) {
    if (approval.status === 'pending' && new Date(approval.expires) < now) {
      approval.status = 'expired';
    }
  }

  function result(tool, reply, verified = true, plan = null, resultMode = null) {
    return {
      state, tool, reply, verified,
      plan: plan || `Use ${tool}`,
      mode: resultMode || mode || 'demo',
    };
  }

  if (!text || ['help', 'commands', '?'].includes(lowered)) {
    return result('help', HELP_TEXT);
  }

  let match = lowered.match(/^(approve|reject|snooze)\s+(\d+)$/);
  if (match) {
    const approval = state.approvals.find((a) => a.id === Number(match[2]));
    if (!approval || approval.status !== 'pending') {
      return result('approval_inbox',
        'That request is not waiting anymore (it may have expired after 48 hours).', false);
    }
    if (match[1] === 'reject') {
      approval.status = 'rejected';
      return result('approval_inbox',
        `Rejected request ${approval.id}. Nothing was deleted. Verified: ${state.cards.length} flashcard(s) and ${state.notes.length} note(s) still saved.`,
        approval.status === 'rejected');
    }
    if (match[1] === 'snooze') {
      approval.expires = isoDateTime(new Date(now.getTime() + 48 * 60 * 60 * 1000));
      return result('approval_inbox',
        `Snoozed request ${approval.id} for 48 more hours. Verified.`,
        approval.status === 'pending');
    }
    approval.status = 'approved';
    if (approval.action === 'delete_flashcards') {
      const removed = state.cards.length;
      state.cards = [];
      state.activeReview = null;
      state.activeQuiz = null;
      return result('approval_inbox',
        `Approved request ${approval.id}. Deleted ${removed} flashcard(s). Verified: 0 flashcards remain. Your ${state.notes.length} note(s) were not touched.`,
        state.cards.length === 0);
    }
    const removed = state.notes.length;
    state.notes = [];
    return result('approval_inbox',
      `Approved request ${approval.id}. Cleared ${removed} note(s). Verified: 0 notes remain. Your ${state.cards.length} flashcard(s) were not touched.`,
      state.notes.length === 0);
  }
  match = text.match(/^edit\s+(\d+)\s+(.+)/is);
  if (match) {
    const approval = state.approvals.find((a) => a.id === Number(match[1]));
    if (!approval || approval.status !== 'pending') {
      return result('approval_inbox', 'That request is not waiting anymore.', false);
    }
    const edited = match[2].trim();
    if (/note/i.test(edited)) {
      approval.action = 'clear_notes';
      approval.consequence = 'Edited by you: approving clears every saved note. Flashcards stay. This cannot be undone.';
    } else if (/flashcard|deck/i.test(edited)) {
      approval.action = 'delete_flashcards';
      approval.consequence = 'Edited by you: approving deletes every flashcard. Notes stay. This cannot be undone.';
    } else {
      approval.consequence = `Edited by you: ${edited}. Approving carries out the original request only.`;
    }
    approval.command = edited;
    return result('approval_inbox',
      `Edited request ${approval.id}. It stays in the inbox until you approve or reject it. Verified.`,
      approval.command === edited);
  }
  if (['approvals', 'approval inbox', 'inbox'].includes(lowered)) {
    const pending = state.approvals.filter((a) => a.status === 'pending');
    if (!pending.length) {
      return result('approval_inbox', 'Approval inbox is empty. Nothing needs your yes.');
    }
    const rows = pending.map((a) =>
      `  Request ${a.id} [${a.risk} risk] ${a.consequence} Expires ${fmt(new Date(a.expires))}. Say approve ${a.id}, edit ${a.id} <safer scope>, reject ${a.id}, or snooze ${a.id}.`).join('\n');
    return result('approval_inbox', `Waiting for your yes:\n${rows}`);
  }

  if (/^(delete|clear|remove)\s+(all\s+)?(the\s+)?(flashcards?|deck|cards?)\b/.test(lowered)) {
    const cardsBefore = state.cards.length;
    const approval = makeApproval(state, now, 'delete_flashcards', text, 'high',
      `Approving deletes all ${state.cards.length} flashcard(s) and their review schedules. Your notes stay. This cannot be undone.`);
    return result('approval_inbox',
      `That needs your yes first. Request ${approval.id} is in the approval inbox [high risk]. Nothing was deleted. Say approve ${approval.id} to delete every flashcard, or reject ${approval.id}.`,
      state.approvals.some((a) => a.id === approval.id && a.status === 'pending')
        && state.cards.length === cardsBefore,
      'Gate destructive delete behind approval');
  }
  if (/^(delete|clear|remove)\s+(all\s+)?(the\s+)?notes?\b/.test(lowered)) {
    const notesBefore = state.notes.length;
    const approval = makeApproval(state, now, 'clear_notes', text, 'high',
      `Approving clears all ${state.notes.length} saved note(s). Your flashcards stay. This cannot be undone.`);
    return result('approval_inbox',
      `That needs your yes first. Request ${approval.id} is in the approval inbox [high risk]. Nothing was cleared. Say approve ${approval.id} to clear every note, or reject ${approval.id}.`,
      state.approvals.some((a) => a.id === approval.id && a.status === 'pending')
        && state.notes.length === notesBefore,
      'Gate destructive clear behind approval');
  }

  if (['preferences', 'memory', 'what do you remember'].includes(lowered)) {
    const keys = Object.keys(state.preferences).sort();
    if (!keys.length) {
      return result('memory', 'No preferences saved yet. Try: remember my subject is biology');
    }
    return result('memory', `Saved preferences:\n${keys.map((k) => `  ${k}: ${state.preferences[k]}`).join('\n')}`);
  }
  if (['forget everything', 'forget preferences', 'clear memory'].includes(lowered)) {
    state.preferences = {};
    return result('memory',
      'Preferences cleared. Verified: memory is empty. Notes and flashcards were not touched.',
      Object.keys(state.preferences).length === 0);
  }
  match = text.match(/^remember (?:that )?(?:my )?(.+?) is (.+)/i);
  if (match) {
    const key = match[1].trim().toLowerCase().replace('preferred ', '');
    const value = match[2].trim().replace(/\.$/, '');
    state.preferences[key] = value;
    return result('memory', `Saved: ${key} is ${value}. Verified in memory.`,
      state.preferences[key] === value);
  }

  match = text.match(/^(?:add\s+)?note(?:\s+about\s+(.+?))?\s*:\s*(.+)/is);
  if (match && match[2].trim()) {
    const topic = (match[1] || state.preferences.subject || 'general').trim();
    const note = addNote(state, topic, match[2]);
    return result('notes',
      `Note ${note.id} saved under ${note.topic}. Verified: ${state.notes.length} note(s) saved. Say make flashcards when you are ready.`,
      state.notes.some((n) => n.id === note.id),
      'Save the note with its topic, verify the count');
  }
  if (['my notes', 'show notes', 'list notes', 'notes'].includes(lowered)) {
    if (!state.notes.length) {
      return result('notes', 'No notes saved yet. Try: add note: Photosynthesis is the process plants use to make food');
    }
    const rows = state.notes.map((n) => `  ${n.id}. [${n.topic}] ${n.text}`).join('\n');
    return result('notes', `Your notes (${state.notes.length}):\n${rows}`);
  }

  if (['make flashcards', 'flashcards from my notes', 'create flashcards', 'make cards', 'generate flashcards'].includes(lowered)) {
    if (!state.notes.length) {
      return result('flashcards',
        'No notes yet, so there is nothing to turn into flashcards. Add a note first, for example: add note: Gravity is the force that pulls objects together',
        false, 'Check notes exist before building cards');
    }
    const before = state.cards.length;
    const { created, definitionsFound } = extractCards(state, now);
    const made = created.definition + created.cloze;
    const verified = state.cards.length === before + made;
    if (made === 0 && definitionsFound === 0) {
      return result('flashcards',
        "I read your notes but found no definitional sentences like 'X is ...' and no long key terms to blank out, so no cards were made. Add a note with a clear definition and try again.",
        verified, 'Extract definitions and cloze terms, dedupe, verify count');
    }
    const noteLine = definitionsFound ? ''
      : ' No definitional sentences were found, so these are fill in the blank cards only.';
    return result('flashcards',
      `Made ${made} new flashcard(s): ${created.definition} definition, ${created.cloze} fill in the blank. Verified: ${state.cards.length} card(s) in your deck, all due for a first review.${noteLine}`,
      verified, 'Extract definitions and cloze terms, dedupe, verify count');
  }
  if (['my flashcards', 'show flashcards', 'list flashcards', 'flashcards'].includes(lowered)) {
    if (!state.cards.length) {
      return result('flashcards', 'No flashcards yet. Add notes, then say make flashcards.');
    }
    const rows = state.cards.map((c) => `  ${c.id}. [${c.topic}] ${c.front}`).join('\n');
    return result('flashcards', `Your flashcards (${state.cards.length}):\n${rows}`);
  }
  if (['due cards', 'cards due', 'how many due', 'due'].includes(lowered)) {
    if (!state.cards.length) {
      return result('review', 'No flashcards yet. Add notes, then say make flashcards.');
    }
    const due = dueCards(state, now);
    if (!due.length) {
      const nxt = [...state.cards].sort((a, b) => a.due.localeCompare(b.due))[0];
      return result('review', `0 cards due now. Next card is due ${fmt(new Date(nxt.due))}.`);
    }
    return result('review', `${due.length} card(s) due now of ${state.cards.length} total. Say review to start.`);
  }

  if (['review', 'review flashcards', 'start review', 'review cards'].includes(lowered)) {
    const due = dueCards(state, now);
    if (!due.length) {
      if (!state.cards.length) {
        return result('review', 'No flashcards yet. Add notes, then say make flashcards.', false);
      }
      const nxt = [...state.cards].sort((a, b) => a.due.localeCompare(b.due))[0];
      return result('review', `Nothing due right now. Next card is due ${fmt(new Date(nxt.due))}.`);
    }
    const card = due[0];
    state.activeReview = card.id;
    return result('review',
      `Reviewing ${due.length} due card(s). Card ${card.id} [${card.topic}]:\n${card.front}\nReply answer: <your answer>, or I knew it / I forgot.`,
      state.activeReview === card.id,
      'Show the front only, grade on answer, schedule next review');
  }

  function finishReview(good, gradedNote) {
    const card = state.cards.find((c) => c.id === state.activeReview);
    if (!card) {
      state.activeReview = null;
      return result('review', 'That card is gone. Say review to pick up the next due card.', false);
    }
    const schedule = gradeCard(card, good, now);
    state.activeReview = null;
    const lines = [`${good ? 'Correct.' : 'Not quite.'} ${gradedNote}`,
      `Answer: ${card.back}`,
      `Scheduled: ${schedule} (ease ${card.ease}). Verified in your deck.`];
    const due = dueCards(state, now);
    if (due.length) {
      state.activeReview = due[0].id;
      lines.push(`Next card ${due[0].id} [${due[0].topic}]: ${due[0].front}`);
    } else {
      lines.push('Review queue clear for now. Well done.');
    }
    return result('review', lines.join('\n'), new Date(card.due) > now,
      'Grade, apply SM-2 lite scheduling, verify due date');
  }

  if (['i knew it', 'i know it', 'knew it', 'i got it'].includes(lowered)) {
    if (state.activeReview === null) {
      return result('review', 'No card is on screen. Say review first.', false);
    }
    return finishReview(true, 'Self graded as known.');
  }
  if (['i forgot', 'forgot', "i don't know", 'i dont know', 'no idea'].includes(lowered)) {
    if (state.activeReview === null) {
      return result('review', 'No card is on screen. Say review first.', false);
    }
    return finishReview(false, 'Self graded as forgotten. It will come back soon.');
  }

  match = lowered.match(/^quiz me(?:\s+on\s+(.+))?$/);
  if (match || ['quiz', 'start quiz'].includes(lowered)) {
    const topic = match && match[1] ? match[1].trim() : null;
    const { quiz } = buildQuiz(state, topic);
    if (!quiz) {
      if (topic) {
        return result('quiz',
          `No flashcards on ${topic} yet, so I cannot quiz you on it honestly. Add notes about it and say make flashcards.`, false);
      }
      return result('quiz',
        'No flashcards yet, so there is nothing to quiz you on. Add notes, then say make flashcards.', false);
    }
    state.activeQuiz = quiz;
    const kind = quiz.multipleChoice ? 'multiple choice'
      : 'short answer, because fewer than 4 cards are available for honest distractors';
    return result('quiz',
      `Quiz on ${quiz.topic}: ${quiz.questions.length} question(s), ${kind}.\n${quizQuestionText(quiz)}`,
      state.activeQuiz === quiz,
      'Build questions from your cards, distractors from other answers');
  }
  if (['my scores', 'scores', 'progress', 'my progress'].includes(lowered)) {
    if (!state.scores.length) {
      return result('quiz', 'No quiz scores yet. Say quiz me to take your first quiz.');
    }
    const rows = state.scores.map((s) => `  ${s.date}: ${s.correct} of ${s.total} on ${s.topic}`).join('\n');
    const totalCorrect = state.scores.reduce((sum, s) => sum + s.correct, 0);
    const totalAsked = state.scores.reduce((sum, s) => sum + s.total, 0);
    return result('quiz',
      `Quiz scores:\n${rows}\nOverall: ${totalCorrect} of ${totalAsked} correct across ${state.scores.length} quiz(zes).`);
  }

  match = text.match(/^answer\s*:?\s*(.+)/is);
  if (match) {
    const given = match[1].trim();
    if (state.activeQuiz) {
      const quiz = state.activeQuiz;
      const question = quiz.questions[quiz.index];
      let correct;
      if (question.options.length) {
        const letter = given.trim().toUpperCase();
        correct = letter.length === 1 && 'ABCD'.includes(letter)
          ? 'ABCD'.indexOf(letter) === question.correctIndex
          : answerMatches(given, question.answer);
      } else {
        correct = answerMatches(given, question.answer);
      }
      if (correct) quiz.correct += 1;
      const lines = [`${correct ? 'Correct.' : 'Not quite.'} Answer: ${question.answer}`];
      quiz.index += 1;
      if (quiz.index < quiz.questions.length) {
        lines.push(quizQuestionText(quiz));
        return result('quiz', lines.join('\n'),
          state.activeQuiz.index === quiz.index,
          'Grade the answer, advance the quiz, verify progress');
      }
      const score = {
        id: nextId(state), topic: quiz.topic, correct: quiz.correct,
        total: quiz.questions.length, date: isoDate(now),
      };
      state.scores.push(score);
      state.activeQuiz = null;
      lines.push(`Quiz finished: ${score.correct} of ${score.total} on ${score.topic}. Verified in your scores. Say my scores any time.`);
      return result('quiz', lines.join('\n'),
        state.scores.some((s) => s.id === score.id),
        'Grade the final answer, store the score, verify it');
    }
    if (state.activeReview !== null) {
      const card = state.cards.find((c) => c.id === state.activeReview);
      if (!card) {
        state.activeReview = null;
        return result('review', 'That card is gone. Say review to continue.', false);
      }
      return finishReview(answerMatches(given, card.back),
        'Graded by keyword overlap with the card answer.');
    }
    return result('answer',
      'Nothing is waiting for an answer. Say review or quiz me first.', false);
  }

  if (['show plan', 'my plan', 'study plan', 'plan'].includes(lowered)) {
    if (!state.plan) {
      return result('plan', 'No study plan yet. Try: plan: exam in 10 days, topics algebra, biology, 60 minutes a day');
    }
    return result('plan', planText(state.plan));
  }
  match = text.match(/^(?:make\s+)?(?:a\s+)?(?:study\s+)?plan\s*:?\s+(.+)/is);
  if (match && (lowered.includes('exam') || lowered.includes('topics'))) {
    const body = match[1];
    let examDate = null;
    const dateMatch = body.match(/exam\s+on\s+(\d{4}-\d{2}-\d{2})/i);
    const inDays = body.match(/exam\s+in\s+(\d+)\s+days?/i);
    if (dateMatch) {
      const parsed = new Date(`${dateMatch[1]}T00:00:00`);
      if (!Number.isNaN(parsed.getTime())) examDate = parsed;
    } else if (inDays) {
      examDate = addDays(now, Number(inDays[1]));
    }
    if (!examDate || isoDate(examDate) <= isoDate(now)) {
      return result('plan',
        'I need a future exam date. Try: plan: exam in 10 days, topics algebra, biology, 60 minutes a day. Or: plan: exam on 2027-01-15, topics algebra, biology',
        false);
    }
    const minutesMatch = body.match(/(\d+)\s*(?:minutes|min)\s*(?:a|per)?\s*day/i);
    let minutes;
    if (minutesMatch) {
      minutes = Number(minutesMatch[1]);
    } else {
      const remembered = String(state.preferences['session length'] || '').match(/\d+/);
      minutes = remembered ? Number(remembered[0]) : 60;
    }
    let topics = [];
    const topicsMatch = body.match(/topics?\s*:?\s+(.+?)(?:,?\s*\d+\s*(?:minutes|min)\s*(?:a|per)?\s*day|$)/is);
    if (topicsMatch) {
      const raw = topicsMatch[1].replace(/\bexam\s+(in\s+\d+\s+days?|on\s+\d{4}-\d{2}-\d{2})\b/i, '');
      topics = raw.split(/,|\band\b/).map((t) => t.trim().replace(/^[ .]+|[ .]+$/g, '')).filter(Boolean);
    }
    if (!topics.length && state.preferences.subject) topics = [state.preferences.subject];
    if (!topics.length) {
      return result('plan',
        'Tell me the topics too. Try: plan: exam in 10 days, topics algebra, biology, 60 minutes a day',
        false);
    }
    const plan = buildPlan(state, now, examDate, topics, minutes);
    const expectedDays = Math.round((new Date(`${isoDate(examDate)}T00:00:00`)
      - new Date(`${isoDate(now)}T00:00:00`)) / 86400000);
    return result('plan',
      `${planText(plan)}\nSaved. Verified in your plan. Say show plan any time, briefing shows today's session.`,
      state.plan === plan && plan.sessions.length === expectedDays,
      'Spread topics to the exam, revision days last, verify session count');
  }

  match = lowered.match(/^start focus(?:\s+(\d+)\s*(?:minutes|min))?(?:\s+on\s+(.+))?$/);
  if (match) {
    let minutes = match[1] ? Number(match[1]) : null;
    if (minutes === null) {
      const remembered = String(state.preferences['session length'] || '').match(/\d+/);
      minutes = remembered ? Number(remembered[0]) : 25;
    }
    const topic = (match[2] || state.preferences.subject || 'general study').trim();
    state.activeFocus = { topic, minutes, started: isoDateTime(now) };
    return result('focus',
      `Focus started: ${minutes} minutes on ${topic}. Say finish focus when you are done and I will log it. Verified.`,
      state.activeFocus.topic === topic,
      'Start a timed focus session on the named topic');
  }
  match = lowered.match(/^finish focus(?:\s+(\d+)\s*(?:minutes|min))?$/);
  if (match || ['end focus', 'done focus', 'stop focus'].includes(lowered)) {
    if (!state.activeFocus) {
      return result('focus', 'No focus session is running. Try: start focus 25 minutes on algebra', false);
    }
    const active = state.activeFocus;
    const minutes = match && match[1] ? Number(match[1]) : active.minutes;
    const session = { id: nextId(state), topic: active.topic, minutes, date: isoDate(now) };
    state.focusSessions.push(session);
    state.activeFocus = null;
    return result('focus',
      `Focus logged: ${minutes} minutes on ${session.topic}. Verified: ${focusMinutesOn(state, isoDate(now))} focus minute(s) today, streak ${studyStreak(state, now)} day(s).`,
      state.focusSessions.some((s) => s.id === session.id),
      'Log the finished session, verify today total and streak');
  }
  if (['focus today', 'focus', 'my focus'].includes(lowered)) {
    const today = isoDate(now);
    const sessions = state.focusSessions.filter((s) => s.date === today);
    if (!sessions.length) {
      return result('focus', 'No focus logged today yet. Try: start focus 25 minutes on algebra');
    }
    const rows = sessions.map((s) => `  ${s.topic}: ${s.minutes} minutes`).join('\n');
    return result('focus',
      `Focus today: ${focusMinutesOn(state, today)} minute(s) across ${sessions.length} session(s).\n${rows}`);
  }
  if (['study streak', 'streak', 'my streak'].includes(lowered)) {
    const total = state.focusSessions.reduce((sum, s) => sum + s.minutes, 0);
    return result('focus',
      `Study streak: ${studyStreak(state, now)} day(s). Total focus logged: ${total} minute(s) across ${state.focusSessions.length} session(s).`);
  }

  if (['summarize my notes', 'summarise my notes', 'summarize notes', 'summarise notes', 'summary of my notes'].includes(lowered)) {
    if (!state.notes.length) {
      return result('summarize',
        'No notes saved yet, so there is nothing to summarize honestly. Add a note first.', false);
    }
    const top = summarizeNotes(state);
    const lines = [`Summary from your ${state.notes.length} note(s), top sentences by key term frequency:`];
    top.forEach(({ note, sentence }) => lines.push(`  [${note.topic}] ${sentence}.`));
    lines.push('Every line above is copied from your own notes. Nothing invented.');
    return result('summarize', lines.join('\n'), true,
      'Rank note sentences by term frequency, cite the source notes');
  }

  match = text.match(/^explain\s+(.+)/is);
  if (match) {
    let term = match[1].trim().replace(/[?.]+$/, '');
    term = term.replace(/^(what is|the term)\s+/i, '');
    const hits = explainTerm(state, term);
    if (hits.length) {
      return result('explain',
        `Here is what your own material says about ${term}:\n${hits.map((h) => `  ${h}`).join('\n')}`,
        true, 'Search notes and flashcards first, cite the source');
    }
    if (geminiText) return result('gemini', geminiText, true, null, 'live');
    return result('demo',
      `Offline demo mode: ${term} is not in your notes or flashcards, and no working Gemini key is available, so I will not invent an explanation. Add a note about it, or set GEMINI_API_KEY for live answers.`,
      true, 'Search local material first, honest offline fallback', 'demo');
  }

  if (['reminders', 'list reminders', 'my reminders'].includes(lowered)) {
    const openItems = state.reminders.filter((r) => !r.done);
    if (!openItems.length) return result('reminders', 'No open reminders.');
    const rows = openItems.map((r) =>
      `  ${r.id}. ${r.text} (due ${r.due}${r.time ? ` at ${r.time}` : ''})`).join('\n');
    return result('reminders', `Open reminders:\n${rows}`);
  }
  match = lowered.match(/^(?:done|complete|cancel|delete) reminder\s+(\d+)$/);
  if (match) {
    const item = state.reminders.find((r) => r.id === Number(match[1]));
    if (!item || item.done) {
      return result('reminders', 'No open reminder with that number.', false);
    }
    item.done = true;
    const remaining = state.reminders.filter((r) => !r.done).length;
    return result('reminders',
      `Closed reminder: ${item.text}. Verified: ${remaining} open reminder(s) left.`,
      item.done);
  }
  match = text.match(/^remind me\s+(.+)/i);
  if (match) {
    let body = match[1].trim();
    let due = new Date(now);
    const inDays = body.toLowerCase().match(/\bin\s+(\d+)\s+days?\b/);
    if (inDays) {
      due = addDays(now, Number(inDays[1]));
      body = body.replace(/\bin\s+\d+\s+days?\b/i, '');
    } else if (/tomorrow/i.test(body)) {
      due = addDays(now, 1);
      body = body.replace(/\btomorrow\b/i, '');
    } else if (/next week/i.test(body)) {
      due = addDays(now, 7);
      body = body.replace(/\bnext week\b/i, '');
    } else if (/today/i.test(body)) {
      body = body.replace(/\btoday\b/i, '');
    } else {
      for (const [name, index] of Object.entries(WEEKDAYS)) {
        if (new RegExp(`\\b${name}\\b`, 'i').test(body)) {
          const ahead = ((index - now.getDay()) % 7 + 7) % 7 || 7;
          due = addDays(now, ahead);
          body = body.replace(new RegExp(`\\b${name}\\b`, 'i'), '');
          break;
        }
      }
    }
    let timeLabel = null;
    const timeMatch = body.match(/\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b/i);
    if (timeMatch) {
      let hour = Number(timeMatch[1]);
      const minute = Number(timeMatch[2] || 0);
      const suffix = (timeMatch[3] || '').toLowerCase();
      if (suffix === 'pm' && hour < 12) hour += 12;
      if (suffix === 'am' && hour === 12) hour = 0;
      timeLabel = `${pad(hour)}:${pad(minute)}`;
      body = body.slice(0, timeMatch.index) + body.slice(timeMatch.index + timeMatch[0].length);
    }
    let title = body.replace(/\s+/g, ' ').trim().replace(/^[ .]+|[ .]+$/g, '');
    title = title.replace(/^to\s+/i, '');
    if (!title) {
      return result('reminders',
        'Tell me what to remind you about, for example: remind me tomorrow at 9am to review flashcards',
        false);
    }
    const item = { id: nextId(state), text: title, due: isoDate(due), time: timeLabel, done: false };
    state.reminders.push(item);
    const when = item.due + (timeLabel ? ` at ${timeLabel}` : '');
    return result('reminders',
      `Reminder ${item.id} saved: ${title} (due ${when}). Verified in your reminders.`,
      state.reminders.some((r) => r.id === item.id),
      'Parse the day and time, save, verify');
  }

  if (['follow ups', 'followups', 'my follow ups', 'open threads'].includes(lowered)) {
    const openItems = state.followups.filter((f) => f.status === 'open');
    if (!openItems.length) {
      return result('followups', 'No open follow ups. Every thread is closed.');
    }
    const rows = openItems.map((f) => `  ${f.id}. ${f.text}`).join('\n');
    return result('followups', `Open follow ups:\n${rows}`);
  }
  match = text.match(/^(?:done|resolve|close) follow ?up\s+(.+)/i);
  if (match) {
    const query = match[1].trim();
    for (const item of state.followups) {
      if (item.status === 'open'
        && (query === String(item.id) || item.text.toLowerCase().includes(query.toLowerCase()))) {
        item.status = 'closed';
        const remaining = state.followups.filter((f) => f.status === 'open').length;
        return result('followups',
          `Resolved follow up: ${item.text}. Verified: ${remaining} still open.`,
          item.status === 'closed');
      }
    }
    return result('followups', 'No open follow up matches that.', false);
  }
  match = text.match(/^follow up (?:on |with )?(.+)/i);
  if (match) {
    const item = { id: nextId(state), text: match[1].trim(), status: 'open' };
    state.followups.push(item);
    return result('followups',
      `Tracking follow up ${item.id}: ${item.text}. It stays open until you resolve it. Verified.`,
      state.followups.some((f) => f.id === item.id));
  }

  if (['briefing', 'daily briefing', 'morning briefing'].includes(lowered)) {
    return result('briefing', briefing(state, now), true,
      'Gather due cards, plan, reminders, follow ups, streak');
  }
  if (['voice', 'voice input', 'can you hear me'].includes(lowered)) {
    return result('voice',
      'Voice input and output use the platform speech tools where they exist. On the web app the Voice and Speak buttons use the browser speech tools when available. Typed input always works and carries out commands exactly the same way.');
  }

  if (geminiText) return result('gemini', geminiText, true, null, 'live');
  return result('demo',
    'Offline demo mode: no working Gemini key is available, so I will not invent an answer to that. Every local study tool still works. Try help, add note: ..., make flashcards, review, or quiz me. Set GEMINI_API_KEY for live answers.',
    true, null, 'demo');
}

module.exports = { blankState, handle, briefing, HELP_TEXT };
