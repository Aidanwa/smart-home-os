// The workout being logged, kept in localStorage until Finish so a refresh or a sleeping phone
// doesn't lose it. Also starts one from a saved workout or a past one.
import type { Exercise, ExerciseKind, ExerciseSession, Workout, WorkoutSet, WorkoutTemplate } from './api';

export const DRAFT = 'health-workout-draft';

/** A drop continuing a set: lighter weight, no rest; it shares the set's tick and counts with it as one set. */
export interface DraftDrop { weight: number | null; reps: number | null }
/** warmup: a warm-up set (missing in drafts saved before warm-ups existed). */
export interface DraftSet { weight: number | null; reps: number | null; done: boolean; warmup?: boolean; drops?: DraftDrop[] }
export interface DraftEntry {
  key: string; exercise_id: string; name: string; kind: ExerciseKind;
  sets: DraftSet[]; effort: number | null; distance: number | null; minutes: number | null;
  last: ExerciseSession | null; open: boolean;
  lastLoaded?: boolean;  // the last session was looked up (there may be none)
  superset_next?: boolean;  // done as a superset with the exercise below it
  treadmill?: boolean; incline?: number | null;  // a treadmill run's incline (%)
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

export function entryFor(ex: { id: string; name: string; kind: ExerciseKind; builtin_key?: string | null }, sets: DraftSet[], open = false): DraftEntry {
  return {
    ...(ex.builtin_key === 'treadmill' ? { treadmill: true, incline: null } : {}),
    key: `${ex.id}-${Math.random().toString(36).slice(2, 9)}`, exercise_id: ex.id, name: ex.name, kind: ex.kind,
    sets: ex.kind === 'strength' ? sets : [], effort: null, distance: null, minutes: null, last: null, open,
  };
}

const blank = (): DraftSet => ({ weight: null, reps: null, done: false });

/** Saved sets grouped as the logger shows them: each set with the drops that followed it. */
export function groupSets(sets: WorkoutSet[]): { set: WorkoutSet; drops: WorkoutSet[] }[] {
  const out: { set: WorkoutSet; drops: WorkoutSet[] }[] = [];
  for (const s of sets) {
    if (s.drop && out.length) out[out.length - 1].drops.push(s);
    else out.push({ set: s, drops: [] });
  }
  return out;
}

/** Open the first exercise, and the rest of its superset. */
function openFirst(entries: DraftEntry[]): DraftEntry[] {
  let open = true;
  return entries.map(e => { const x = { ...e, open }; open = open && !!e.superset_next; return x; });
}

/** A past workout to do again: its exercises, sets, warm-ups, drops and supersets, with every box
 *  empty (last time's numbers show greyed in them). */
export function draftFromWorkout(w: Workout): Draft {
  return {
    ...emptyDraft(),
    entries: openFirst(w.entries.map(e => ({
      ...entryFor({ id: e.exercise_id, name: e.exercise, kind: e.kind, builtin_key: e.builtin_key },
        e.sets.length ? groupSets(e.sets).map(g => ({ ...blank(), warmup: !!g.set.warmup,
          ...(g.drops.length ? { drops: g.drops.map(() => ({ weight: null, reps: null })) } : {}) })) : [blank()]),
      superset_next: !!e.superset_next,
    }))),
  };
}

/** A saved workout: its exercises with empty set rows (last time's numbers show as hints). */
export function draftFromTemplate(t: WorkoutTemplate, exercises: Exercise[]): Draft {
  const byId = new Map(exercises.map(e => [e.id, e]));
  const entries = t.exercises.flatMap(x => {
    const ex = byId.get(x.exercise_id);
    return ex ? [{ ...entryFor(ex, Array.from({ length: Math.max(1, x.sets) }, blank)), superset_next: !!x.superset_next }] : [];
  });
  return { ...emptyDraft(), entries: openFirst(unlinkLast(entries)) };
}

/** The last exercise can't link to a next one. */
function unlinkLast<T extends { superset_next?: boolean }>(list: T[]): T[] {
  const last = list[list.length - 1];
  return last?.superset_next ? [...list.slice(0, -1), { ...last, superset_next: false }] : list;
}

/** Take exercise i out of the list. If it ended a superset, the one above no longer links on. */
export function removeAt<T extends { superset_next?: boolean }>(list: T[], i: number): T[] {
  const out = [...list];
  if (i > 0 && out[i - 1].superset_next && !out[i].superset_next) out[i - 1] = { ...out[i - 1], superset_next: false };
  out.splice(i, 1);
  return unlinkLast(out);
}

/** Move exercise `from` to `to`. It leaves its superset; dropped inside another one, it joins it. */
export function moveTo<T extends { superset_next?: boolean }>(list: T[], from: number, to: number): T[] {
  if (from === to) return list;
  const moved = { ...list[from], superset_next: false };
  const out = removeAt(list, from);
  out.splice(to, 0, moved);
  if (to > 0 && to < out.length - 1 && out[to - 1].superset_next) out[to] = { ...moved, superset_next: true };
  return unlinkLast(out);
}

/** Where exercise i's superset starts (i itself when it isn't in one). */
export function supersetStart(list: { superset_next?: boolean }[], i: number) {
  while (i > 0 && list[i - 1].superset_next) i--;
  return i;
}

/** Replace the draft and open the logger. */
export function startDraft(d: Draft, go: (p: string) => void) {
  localStorage.setItem(DRAFT, JSON.stringify(d));
  go('workouts/new');
}

/** What a draft or workout would save as: each exercise, how many set rows (drops aren't rows), and supersets. */
export function templateExercises(entries: { exercise_id: string; kind: ExerciseKind; sets: { drop?: boolean; reps: number | null }[]; superset_next?: boolean }[]) {
  return unlinkLast(entries.map(e => ({
    exercise_id: e.exercise_id, sets: e.kind !== 'strength' ? 0 : Math.max(1, e.sets.filter(s => !s.drop).length),
    ...(e.superset_next ? { superset_next: true } : {}),
  })));
}
