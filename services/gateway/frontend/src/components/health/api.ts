// Types and calls for the Health tab (api/health_routes.py). All values from the hub are in kg,
// metres and seconds; lib/units.ts converts for display.
import { request } from '../../lib/api';
import type { CardioWeek } from './Cardio';

export type TaskKey = 'journal' | 'checkin' | 'steps' | 'outside' | 'weigh_in' | 'water' | 'creatine' | 'protein' | 'workout' | 'cardio';
export type TaskStatus = 'done' | 'missed' | 'no_data' | 'open' | 'off';
export type DayStatus = 'done' | 'partial' | 'missed' | 'open' | 'none' | 'before';

export interface TodayStatus {
  date: string;
  /** rest_day: only on the workout task, true when today is marked a rest day. */
  tasks: { key: TaskKey; label: string; status: TaskStatus; value: number | null; target: number | null; rest_day?: boolean }[];
  all_done: boolean;
  days: { date: string; status: DayStatus; tasks: Partial<Record<TaskKey, TaskStatus>> }[];
  streak: number;
  week: { workouts: number; goal: number | null; days_left: number; behind: boolean };
  cardio: CardioWeek;
}

export type GoalKey = 'journal_words' | 'workouts_per_week' | 'outside_minutes' | 'steps' | 'water_glasses' | 'creatine_grams' | 'protein_grams' | 'cardio_minutes';

export interface Profile {
  exists: boolean;
  height_cm: number | null;
  birth_date: string | null;
  sex: 'male' | 'female' | null;
  uses_scale: boolean;
  scale_margin_kg: number;
  start_weight_kg: number | null;
  goals: Partial<Record<GoalKey, number>>;
  daily_tasks: TaskKey[];
  task_options: { key: TaskKey; label: string; goal: GoalKey | null }[];
}

export interface Drink {
  id: string;
  kind: 'caffeine' | 'alcohol' | 'water' | 'creatine' | 'protein_intake';
  name: string;
  amount: number;        // per serving: mg of caffeine, standard drinks, glasses of water, or grams of creatine or protein
  serving: string | null;
  default: boolean;
}

export interface Sample {
  id: number; metric: string; value: number; unit: string | null; start: string; end: string | null;
  label: string | null; source: string; date: string; key: string | null; weighin_id: string | null; deleted: boolean;
}

/** strength: sets; cardio: distance and time; sport: time and effort (games, classes, hikes). */
export type ExerciseKind = 'strength' | 'cardio' | 'sport';

export interface Exercise {
  id: string; name: string; kind: ExerciseKind; category: string | null; equipment: string | null;
  primary_muscles: string[]; secondary_muscles: string[]; hidden: boolean; builtin: boolean;
  builtin_key?: string | null;  // a built-in's key ("treadmill" gets an incline box)
}

/** warmup: logged but left out of stats, records and muscle counts. drop: a drop continuing the set
 *  before it; the two count as one set, and drops add only to volume. */
export interface WorkoutSet { reps: number | null; weight_kg: number | null; effort: number | null; warmup?: boolean; drop?: boolean }

export interface WorkoutEntry {
  id: string; exercise_id: string; exercise: string; kind: ExerciseKind; category: string | null;
  primary_muscles: string[]; secondary_muscles: string[]; effort: number | null; sets: WorkoutSet[];
  distance_m: number | null; duration_s: number | null; pace_s_per_km: number | null; notes: string | null;
  superset_next?: boolean;  // done as a superset with the next entry
  incline_pct?: number | null; builtin_key?: string | null;
}

export interface Workout {
  id: string; started_at: string; ended_at: string | null; date: string; notes: string | null; source: string;
  entries: WorkoutEntry[];
}

export interface LiftStats {
  sets?: number; reps?: number; top_weight_kg?: number | null; best_set_reps?: number | null;
  volume_kg?: number; e1rm_kg?: number | null;
  distance_m?: number | null; duration_s?: number | null; pace_s_per_km?: number | null;
}

export interface EntryAnalysis {
  exercise: string; exercise_id: string; kind: ExerciseKind; category: string | null;
  now: LiftStats; sessions_before: number; first_time: boolean;
  last: (LiftStats & { date: string }) | null;
  prs: ('e1rm' | 'top_weight' | 'volume' | 'reps' | 'pace' | 'distance' | 'duration')[];
  changes: { volume_pct?: number | null; e1rm_pct?: number | null; top_weight_kg?: number | null; reps?: number;
             pace_s_per_km?: number | null; distance_pct?: number | null; duration_pct?: number | null };
}

export interface WorkoutAnalysis {
  workout_id: string; date: string; duration_s: number | null; total_volume_kg: number; prs: number; improved: number;
  entries: EntryAnalysis[];
}

export interface ExerciseSession {
  date: string; workout_id: string; sets: WorkoutSet[]; effort: number | null;
  distance_m: number | null; duration_s: number | null; incline_pct?: number | null; stats: LiftStats;
}

/** A saved workout: exercises and how many set rows to start with. No weights: the logger shows last time's. */
export interface WorkoutTemplate { id: string; name: string; exercises: { exercise_id: string; sets: number; superset_next?: boolean }[] }

export interface JournalDay { date: string; words: number; updated_at: string | null }
export interface Photo { id: string; taken_at: string; date: string; angle: string | null; size_bytes: number }

/** GET JSON, or null after a toast saying what failed. */
export async function getJSON<T>(url: string, what: string): Promise<T | null> {
  let out: T | null = null;
  await request(what, async () => {
    const res = await fetch(url);
    if (res.ok) out = await res.json();
    return res;
  });
  return out;
}

/** POST/PUT/DELETE with a JSON body; the parsed reply, or null after a toast. */
export async function send<T = unknown>(method: string, url: string, body: unknown, what: string): Promise<T | null> {
  let out: T | null = null;
  const ok = await request(what, async () => {
    const res = await fetch(url, {
      method, headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (res.ok && res.status !== 204) out = await res.json();
    return res;
  });
  return ok ? (out ?? ({} as T)) : null;
}

/** Today in the home's time zone isn't known here; the hub's /today answers with its date. */
export function localISODate(d = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** An ISO time as a datetime-local input's value (this device's time). */
export function toLocalInput(iso: string) {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** A session's length: "45 min", "1 h 30 min", "2 h". */
export function fmtMinutes(seconds: number | null | undefined): string {
  if (!seconds) return '–';
  const m = Math.round(seconds / 60), h = Math.floor(m / 60);
  return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`;
}

export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split('-').map(Number);
  return localISODate(new Date(y, m - 1, d + n));
}

export function dayLabel(iso: string, style: 'short' | 'long' = 'short'): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, style === 'short'
    ? { weekday: 'short' } : { weekday: 'long', month: 'long', day: 'numeric' });
}

/** Fired after anything that changes today's tasks, so the Today view reloads. */
export const HEALTH_CHANGED = 'health-changed';
export const healthChanged = () => window.dispatchEvent(new Event(HEALTH_CHANGED));

export const card = 'bg-neutral-900/40 border border-neutral-800 rounded-2xl p-4 sm:p-5';
export const sectionTitle = 'text-xs font-semibold uppercase tracking-wider text-neutral-500';
export const primaryBtn = 'min-h-11 px-4 rounded-xl text-sm font-medium bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50 transition-colors';
export const quietBtn = 'min-h-11 px-4 rounded-xl text-sm font-medium bg-neutral-800 hover:bg-neutral-700 text-neutral-200 disabled:opacity-50 transition-colors';
export const fieldInput = 'w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5 text-sm text-neutral-100 focus:outline-none focus:border-neutral-600';

export const CATEGORY_TEXT: Record<string, string> = {
  push: 'Push', pull: 'Pull', legs: 'Legs', core: 'Core', full_body: 'Full body', cardio: 'Cardio', sport: 'Sports & activities',
};

/** "🏆 2 new records" etc., for the celebration's title. */
export function analysisHeadline(a: WorkoutAnalysis | null): { emoji: string; title: string } {
  if (!a) return { emoji: '💪', title: 'Workout saved' };
  if (a.prs > 0) return { emoji: '🏆', title: a.prs === 1 ? 'New personal record' : `${a.prs} new personal records` };
  if (a.improved > 0) return { emoji: '💪', title: 'Stronger than last time' };
  return { emoji: '✅', title: 'Workout done' };
}
