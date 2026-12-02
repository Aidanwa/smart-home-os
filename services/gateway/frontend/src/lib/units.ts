import { useSyncExternalStore } from 'react';
import { request } from './api';

/** The signed-in user's weight and distance units (Settings → Account), stored in their ui_settings
 *  as `weight_unit` ("lb" default, or "kg") and `distance_unit` ("mi" default, or "km"). The hub
 *  keeps kg and metres; this only changes what's shown and typed. */
export type WeightUnit = 'lb' | 'kg';
export type DistanceUnit = 'mi' | 'km';
export interface Units { weight: WeightUnit; distance: DistanceUnit }

let units: Units = { weight: 'lb', distance: 'mi' };
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach(l => l());

function load() {
  loaded ??= fetch('/api/platform/preferences')
    .then(r => (r.ok ? r.json() : null))
    .then(p => {
      const next: Units = {
        weight: p?.ui_settings?.weight_unit === 'kg' ? 'kg' : 'lb',
        distance: p?.ui_settings?.distance_unit === 'km' ? 'km' : 'mi',
      };
      if (next.weight !== units.weight || next.distance !== units.distance) { units = next; emit(); }
    })
    .catch(() => { loaded = null; });
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useUnits(): Units {
  return useSyncExternalStore(subscribe, () => units);
}

export async function setUnits(next: Partial<Units>): Promise<boolean> {
  const prev = units;
  units = { ...units, ...next };
  emit();
  const ui: Record<string, string> = {};
  if (next.weight) ui.weight_unit = next.weight;
  if (next.distance) ui.distance_unit = next.distance;
  const ok = await request('save your units', () => fetch('/api/platform/preferences', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ui_settings: ui }),
  }));
  if (!ok) { units = prev; emit(); }
  return ok;
}

const KG_PER_LB = 0.45359237;
const M_PER_MI = 1609.344;

export const kgTo = (kg: number, u: WeightUnit) => (u === 'lb' ? kg / KG_PER_LB : kg);
export const toKg = (v: number, u: WeightUnit) => (u === 'lb' ? v * KG_PER_LB : v);
export const mTo = (m: number, u: DistanceUnit) => m / (u === 'mi' ? M_PER_MI : 1000);
export const toM = (v: number, u: DistanceUnit) => v * (u === 'mi' ? M_PER_MI : 1000);

/** "182.4 lb" */
export function fmtWeight(kg: number | null | undefined, u: WeightUnit, digits = 1): string {
  if (kg === null || kg === undefined) return '–';
  return `${round(kgTo(kg, u), digits)} ${u}`;
}

export function fmtDistance(m: number | null | undefined, u: DistanceUnit): string {
  if (m === null || m === undefined) return '–';
  return `${round(mTo(m, u), 2)} ${u}`;
}

/** Seconds per km as "8:05 /mi" in the user's unit. */
export function fmtPace(sPerKm: number | null | undefined, u: DistanceUnit): string {
  if (!sPerKm) return '–';
  const s = Math.round(u === 'mi' ? sPerKm * M_PER_MI / 1000 : sPerKm);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} /${u}`;
}

export function fmtDuration(s: number | null | undefined): string {
  if (!s) return '–';
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}` : `${m}:${String(sec).padStart(2, '0')}`;
}

export function round(v: number, digits = 1): number {
  const f = 10 ** digits;
  return Math.round(v * f) / f;
}
