// Helpers for the Health charts (charts.tsx), kept apart so that file only exports components.
import { useEffect, useState } from 'react';

/** Dark-mode steps of the dataviz reference palette; validated as a set on the card surface. */
export const SERIES = ['#338ced', '#e76624', '#00a888'] as const;

export interface Point { date: string; value: number | null }

export function compact(v: number): string {
  const a = Math.abs(v);
  if (a >= 10_000) return `${Math.round(v / 1000)}K`;
  if (a >= 1000) return v.toLocaleString(undefined, { maximumFractionDigits: 0 });
  return v.toLocaleString(undefined, { maximumFractionDigits: a < 10 ? 1 : 0 });
}

/** Trailing average over `n` days (ignores days with no value; null until there's one). */
export function movingAverage(points: Point[], n = 7): Point[] {
  return points.map((p, i) => {
    const win = points.slice(Math.max(0, i - n + 1), i + 1).map(q => q.value).filter((v): v is number => v !== null);
    return { date: p.date, value: win.length ? win.reduce((a, b) => a + b, 0) / win.length : null };
  });
}

/** The current time, updated on a timer (e.g. a workout's elapsed time). */
export function useNowTick(ms: number, on = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms, on]);
  return now;
}
