import { useSyncExternalStore } from 'react';
import { request } from './api';

/** Whether health is on for the signed-in user (Settings → Account; off by default). The hub keeps
 *  it in their health profile and refuses all health data while it's off (api/health_routes.py).
 *  null until it has loaded. */
let enabled: boolean | null = null;
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();

function apply(next: boolean) {
  if (next === enabled) return;
  enabled = next;
  listeners.forEach(l => l());
}

function load() {
  loaded ??= fetch('/api/health/enabled')
    .then(r => (r.ok ? r.json() : null))
    .then(p => { if (p) apply(p.enabled === true); })
    .catch(() => { loaded = null; });  // try again on the next mount
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useHealthEnabled(): boolean | null {
  return useSyncExternalStore(subscribe, () => enabled);
}

export async function setHealthEnabled(next: boolean): Promise<boolean> {
  const prev = enabled;
  apply(next);
  const ok = await request(next ? 'turn health on' : 'turn health off', () => fetch('/api/health/enabled', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: next }),
  }));
  if (!ok && prev !== null) apply(prev);
  return ok;
}
