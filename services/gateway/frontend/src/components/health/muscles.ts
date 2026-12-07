// The muscle catalogue (health/muscles.py), served in /api/health/metrics → exercise_options.muscles,
// and the Muscles page's report (GET /api/health/muscles).
import { useSyncExternalStore } from 'react';

export interface MuscleHead { key: string; name: string; anatomy: string }
export interface MuscleEntry extends MuscleHead { heads: MuscleHead[] }
export interface MuscleGroup { key: string; name: string; major: boolean; muscles: MuscleEntry[] }

export type GroupStatus = 'under' | 'ok' | 'over' | 'ignored';
export interface Target { min: number; max: number; ignored: boolean; custom: boolean }
interface Last { last: string | null; days_since: number | null }

export interface MuscleReport {
  days: number; from: string; to: string; sessions: number; strength_sets: number; active_minutes: number;
  groups: (Last & {
    key: string; name: string; major: boolean; sets: number; per_week: number; target: Target; status: GroupStatus;
    muscles: (Last & { key: string; name: string; anatomy: string; sets: number; per_week: number;
      heads: (Last & { key: string; name: string; anatomy: string; sets: number; per_week: number })[] })[];
    exercises: { name: string; sets: number }[];
  })[];
  ratios: { key: string; name: string; a: { name: string; per_week: number }; b: { name: string; per_week: number };
    status: 'balanced' | 'a_heavy' | 'b_heavy' | 'too_little' }[];
  leaves: Record<string, { per_week: number; group: string }>;
  limits: { ratio: number; primary: number; secondary: number };
}

let tree: MuscleGroup[] | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

function load() {
  loading ??= fetch('/api/health/metrics')
    .then(r => (r.ok ? r.json() : null))
    .then(p => {
      const t = p?.exercise_options?.muscles;
      if (Array.isArray(t)) { tree = t; listeners.forEach(l => l()); }
      else loading = null;
    })
    .catch(() => { loading = null; });
}

/** The groups → muscles → heads tree; null until loaded. */
export function useMuscleTree(): MuscleGroup[] | null {
  return useSyncExternalStore(l => { listeners.add(l); load(); return () => { listeners.delete(l); }; }, () => tree);
}

/** key → { name, group } for every muscle and head. */
export function muscleIndex(groups: MuscleGroup[] | null): Map<string, { name: string; anatomy: string; group: string }> {
  const out = new Map<string, { name: string; anatomy: string; group: string }>();
  for (const g of groups ?? []) {
    for (const m of g.muscles) {
      out.set(m.key, { name: m.name, anatomy: m.anatomy, group: g.key });
      for (const h of m.heads) out.set(h.key, { name: h.name, anatomy: h.anatomy, group: g.key });
    }
  }
  return out;
}

export const STATUS_COLOR: Record<GroupStatus | 'none', string> = {
  under: '#fbbf24', ok: '#34d399', over: '#fb7185', ignored: '#525252', none: '#3f3f46',
};
export const STATUS_TEXT: Record<GroupStatus, string> = { under: 'Under', ok: 'On target', over: 'Over', ignored: 'Ignored' };

export function sinceText(days: number | null): string {
  if (days === null) return 'not in this range';
  if (days === 0) return 'today';
  if (days === 1) return 'yesterday';
  return `${days} days ago`;
}

export const fmtSets = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));
