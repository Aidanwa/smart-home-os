import { useSyncExternalStore } from 'react';
import { request } from './api';

/** The signed-in user's temperature unit (Settings → Account), stored in their ui_settings as
 *  `temperature_unit`. Devices always report °C; this only changes what's shown and typed.
 *  Notifications with live values use the same setting, per recipient. */
export type TempUnit = 'F' | 'C';

let unit: TempUnit = 'F';
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach(l => l());

function load() {
  loaded ??= fetch('/api/platform/preferences')
    .then(r => (r.ok ? r.json() : null))
    .then(p => {
      const next: TempUnit = p?.ui_settings?.temperature_unit === 'C' ? 'C' : 'F';
      if (next !== unit) { unit = next; emit(); }
    })
    .catch(() => { loaded = null; });  // try again on the next mount
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useTempUnit(): TempUnit {
  return useSyncExternalStore(subscribe, () => unit);
}

export async function setTempUnit(next: TempUnit): Promise<boolean> {
  const prev = unit;
  unit = next;
  emit();
  const ok = await request('save the temperature unit', () => fetch('/api/platform/preferences', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ui_settings: { temperature_unit: next } }),
  }));
  if (!ok) { unit = prev; emit(); }
  return ok;
}

export const cToUnit = (c: number, u: TempUnit) => (u === 'F' ? c * 9 / 5 + 32 : c);
