/** The weekly recap (/api/health/recap, health/recap.py on the hub). Weights in kg, distances in m. */

export type LineKey = 'workouts' | 'cardio' | 'records' | 'weight' | 'tasks' | 'caffeine' | 'alcohol' | 'water' | 'steps' | 'outside' | 'mood' | 'sleep';

export interface RecapRecord {
  exercise: string; kind: string; prs: string[]; workout_id: string; date: string;
  top_weight_kg: number | null; best_set_reps: number | null; e1rm_kg: number | null;
  distance_m: number | null; pace_s_per_km: number | null; duration_s?: number | null;
}

interface Avg { days: number; prev: number | null }

export interface Recap {
  week: string; end: string; in_progress: boolean; prev_week: string; next_week: string | null;
  has_data: boolean; headline: string; lines: LineKey[];
  options: { key: LineKey; label: string }[];
  presets: { minimal: LineKey[]; standard: LineKey[]; everything: LineKey[] };
  workouts: {
    count: number; goal: number | null; prev: number; cardio_m: number; prev_cardio_m: number;
    /** minutes of cardio and sports, and each sport played */
    active_min?: number; prev_active_min?: number; sports?: { name: string; times: number; min: number }[];
  } | null;
  /** cardio and sport minutes, hard ones (effort 7+) counted double */
  cardio: { min: number; hard_min: number; goal: number | null; prev: number } | null;
  records: RecapRecord[] | null;
  weight: { avg_kg: number; days: number; prev_avg_kg: number | null } | null;
  tasks: { days: { date: string; status: string }[]; done: number; judged: number; missed: number } | null;
  caffeine: { avg_mg: number; days: number; prev_avg_mg: number | null } | null;
  alcohol: { total: number; free_days: number; prev_total: number } | null;
  water: ({ avg: number; goal: number | null; goal_days: number } & Avg) | null;
  steps: ({ avg: number } & Avg) | null;
  outside: ({ avg_min: number } & Avg) | null;
  mood: ({ avg: number } & Avg) | null;
  sleep: ({ avg_min: number } & Avg) | null;
}

/** "Nov 24 – 30" or "Nov 24 – Dec 1". */
export function weekLabel(start: string, end: string): string {
  const a = new Date(`${start}T12:00:00`), b = new Date(`${end}T12:00:00`);
  const m = (d: Date) => d.toLocaleDateString(undefined, { month: 'short' });
  return `${m(a)} ${a.getDate()} – ${m(a) === m(b) ? '' : `${m(b)} `}${b.getDate()}`;
}

/** When Today shows the recap card: Sunday from 6 pm, Monday and Tuesday (this device's clock). */
export function recapCardTime(now = new Date()): boolean {
  const d = now.getDay();
  return (d === 0 && now.getHours() >= 18) || d === 1 || d === 2;
}

export const DISMISSED_KEY = 'health-recap-dismissed';
