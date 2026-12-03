import { useSyncExternalStore } from 'react';
import { request } from './api';

/** Whether the calendar is on for the signed-in user (Settings → Connections; off by default). The hub
 *  keeps it in calendar_profiles and refuses calendar data while it's off (api/calendar_routes.py).
 *  null until it has loaded. Settings → Agent shows "Calendar access" only while it's on. */
let enabled: boolean | null = null;
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();

function apply(next: boolean) {
  if (next === enabled) return;
  enabled = next;
  listeners.forEach(l => l());
}

function load() {
  loaded ??= fetch('/api/calendar/enabled')
    .then(r => (r.ok ? r.json() : null))
    .then(p => { if (p) apply(p.enabled === true); })
    .catch(() => { loaded = null; });  // try again on the next mount
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useCalendarEnabled(): boolean | null {
  return useSyncExternalStore(subscribe, () => enabled);
}

/** Turning it on can take a moment (the hub makes the calendars), so this only applies on success. */
export async function setCalendarEnabled(next: boolean): Promise<boolean> {
  const ok = await request(next ? 'turn the calendar on' : 'turn the calendar off', () => fetch('/api/calendar/enabled', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: next }),
  }));
  if (ok) apply(next);
  return ok;
}
