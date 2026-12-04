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

export interface CalendarInfo { id: string; name: string }

let calendars: CalendarInfo[] = [];
let calendarsLoading: Promise<void> | null = null;
const calendarListeners = new Set<() => void>();

function loadCalendars() {
  calendarsLoading ??= fetch('/api/calendar/calendars')
    .then(r => (r.ok ? r.json() : null))
    .then(p => {
      if (!p) return;
      calendars = (p.calendars ?? []).map((c: CalendarInfo) => ({ id: c.id, name: c.name }));
      calendarListeners.forEach(l => l());
    })
    .catch(() => { calendarsLoading = null; });
}

/** The signed-in user's calendars (for routine calendar triggers and conditions); [] while the
 *  calendar is off or before it loads. */
export function useCalendars(): CalendarInfo[] {
  const on = useCalendarEnabled();
  return useSyncExternalStore(
    l => { calendarListeners.add(l); if (on) loadCalendars(); return () => { calendarListeners.delete(l); }; },
    () => (on ? calendars : EMPTY),
  );
}
const EMPTY: CalendarInfo[] = [];
