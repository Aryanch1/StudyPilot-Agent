export interface StudyApproval {
  id: number;
  action: string;
  command: string;
  risk: string;
  consequence: string;
  status: string;
  expires: string;
}

export interface StudyNote {
  id: number;
  topic: string;
  text: string;
}

export interface StudyCard {
  id: number;
  front: string;
  back: string;
  topic: string;
  kind: string;
  ease: number;
  intervalDays: number;
  reps: number;
  lapses: number;
  due: string;
}

export interface StudyPlan {
  examDate: string;
  topics: string[];
  minutesPerDay: number;
  sessions: { date: string; topic: string; minutes: number; kind: string }[];
}

export interface StudyQuiz {
  topic: string;
  questions: {
    cardId: number;
    front: string;
    options: string[];
    correctIndex: number;
    answer: string;
  }[];
  index: number;
  correct: number;
  multipleChoice: boolean;
}

export interface StudyState {
  preferences: Record<string, string>;
  notes: StudyNote[];
  cards: StudyCard[];
  plan: StudyPlan | null;
  focusSessions: { id: number; topic: string; minutes: number; date: string }[];
  activeFocus: { topic: string; minutes: number; started: string } | null;
  activeReview: number | null;
  activeQuiz: StudyQuiz | null;
  scores: { id: number; topic: string; correct: number; total: number; date: string }[];
  approvals: StudyApproval[];
  reminders: { id: number; text: string; due: string; time: string | null; done: boolean }[];
  followups: { id: number; text: string; status: string }[];
  nextId: number;
}

export interface HandleResult {
  state: StudyState;
  tool: string;
  reply: string;
  verified: boolean;
  plan: string;
  mode: string;
}

export function blankState(): StudyState;
export function handle(
  state: StudyState,
  command: string,
  options?: { now?: Date; geminiAnswer?: string | null; mode?: string }
): HandleResult;
export function briefing(state: StudyState, now: Date): string;
export const HELP_TEXT: string;
