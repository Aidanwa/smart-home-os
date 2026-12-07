// The workout being logged, kept in localStorage until Finish so a refresh or a sleeping phone
// doesn't lose it. Also starts one from a saved workout or a past one.
import { kgTo, mTo, round, type Units } from '../../lib/units';
import type { Exercise, ExerciseKind, ExerciseSession, Workout, WorkoutTemplate } from './api';

export const DRAFT = 'health-workout-draft';

/** warmup: a warm-up set (missing in drafts saved before warm-ups existed). */
export interface DraftSet { weight: number | null; reps: number | null; done: boolean; warmup?: boolean }
export interface DraftEntry {
  key: string; exercise_id: string; name: string; kind: ExerciseKind;
  sets: DraftSet[]; effort: number | null; distance: number | null; minutes: number | null;
  last: ExerciseSession | null; open: boolean;
  lastLoaded?: boolean;  // the last session was looked up (there may be none)
}
export interface Draft {
  id: string;  // the workout's id, so sending Finish again can't save it twice
  started_at: string; entries: DraftEntry[]; notes: string;
  rest_until?: number | null; rest_total?: number | null;  // a running rest timer (ms since epoch, s)
}

const newId = () => crypto.randomUUID();

export function readDraft(): Draft | null {
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT) ?? 'null');
    if (!d || !Array.isArray(d.entries)) return null;
    return { ...d, id: d.id ?? newId() };
  } catch { return null; }
}

export const hasDraft = () => readDraft() !== null;
export const emptyDraft = (): Draft => ({ id: newId(), started_at: new Date().toISOString(), entries: [], notes: '' });

export function entryFor(ex: { id: string; name: string; kind: ExerciseKind }, sets: DraftSet[], open = false): DraftEntry {
  return {
    key: `${ex.id}-${Math.random().toString(36).slice(2, 9)}`, exercise_id: ex.id, name: ex.name, kind: ex.kind,
    sets: ex.kind === 'strength' ? sets : [], effort: null, distance: null, minutes: null, last: null, open,
  };
}

const blank = (): DraftSet => ({ weight: null, reps: null, done: false });

/** A past workout to do again: its exercises with its numbers filled in, none ticked. */
export function draftFromWorkout(w: Workout, units: Units): Draft {
  return {
    ...emptyDraft(),
    entries: w.entries.map((e, i) => ({
      ...entryFor({ id: e.exercise_id, name: e.exercise, kind: e.kind },
        e.sets.length ? e.sets.map(s => ({ weight: s.weight_kg === null ? null : round(kgTo(s.weight_kg, units.weight), 1), reps: s.reps, done: false, warmup: !!s.warmup })) : [blank()],
        i === 0),
      distance: e.kind === 'cardio' && e.distance_m ? round(mTo(e.distance_m, units.distance), 2) : null,
      minutes: e.kind !== 'strength' && e.duration_s ? round(e.duration_s / 60, 1) : null,
    })),
  };
}

/** A saved workout: its exercises with empty set rows (last time's numbers show as hints). */
export function draftFromTemplate(t: WorkoutTemplate, exercises: Exercise[]): Draft {
  const byId = new Map(exercises.map(e => [e.id, e]));
  const entries = t.exercises.flatMap(x => {
    const ex = byId.get(x.exercise_id);
    return ex ? [entryFor(ex, Array.from({ length: Math.max(1, x.sets) }, blank))] : [];
  });
  if (entries[0]) entries[0].open = true;
  return { ...emptyDraft(), entries };
}

/** Replace the draft and open the logger. */
export function startDraft(d: Draft, go: (p: string) => void) {
  localStorage.setItem(DRAFT, JSON.stringify(d));
  go('workouts/new');
}

/** What a draft or workout would save as: each exercise and how many set rows. */
export function templateExercises(entries: { exercise_id: string; kind: ExerciseKind; sets: unknown[] }[]) {
  return entries.map(e => ({ exercise_id: e.exercise_id, sets: e.kind !== 'strength' ? 0 : Math.max(1, e.sets.length) }));
}
