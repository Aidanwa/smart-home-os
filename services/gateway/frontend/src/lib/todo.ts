import { useSyncExternalStore } from 'react';
import { request } from './api';

/** Whether the to-do list is on for the signed-in user (Settings → Account; off by default). The hub
 *  keeps it in ui_settings.todo_enabled and refuses to-do routes while it's off (api/todo_routes.py).
 *  null until it has loaded. Off hides the To-do tab, the assistant's switch and the routine options. */
let enabled: boolean | null = null;
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();

function apply(next: boolean) {
  if (next === enabled) return;
  enabled = next;
  listeners.forEach(l => l());
}

function load() {
  loaded ??= fetch('/api/todos/enabled')
    .then(r => (r.ok ? r.json() : null))
    .then(p => { if (p) apply(p.enabled === true); })
    .catch(() => { loaded = null; });  // try again on the next mount
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useTodoEnabled(): boolean | null {
  return useSyncExternalStore(subscribe, () => enabled);
}

export async function setTodoEnabled(next: boolean): Promise<boolean> {
  const ok = await request(next ? 'turn the to-do list on' : 'turn the to-do list off', () => fetch('/api/todos/enabled', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: next }),
  }));
  if (ok) apply(next);
  return ok;
}
