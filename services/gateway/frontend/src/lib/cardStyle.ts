import { useSyncExternalStore } from 'react';
import { request } from './api';

/** How device cards look to the signed-in user (Settings → Account), stored in their ui_settings as
 *  `card_style`: "tile" (small, warmth and colour in a dialog; the default) or "full" (every control
 *  on the card). Also kept in localStorage, so Home doesn't change size while the setting loads. */
export type CardStyle = 'tile' | 'full';

const KEY = 'card-style';
const parse = (v: unknown): CardStyle => (v === 'full' ? 'full' : 'tile');

function cached(): CardStyle {
  try { return parse(localStorage.getItem(KEY)); } catch { return 'tile'; }
}

let style: CardStyle = cached();
let loaded: Promise<void> | null = null;
const listeners = new Set<() => void>();

function apply(next: CardStyle) {
  try { localStorage.setItem(KEY, next); } catch { /* private window: just not remembered here */ }
  if (next === style) return;
  style = next;
  listeners.forEach(l => l());
}

function load() {
  loaded ??= fetch('/api/platform/preferences')
    .then(r => (r.ok ? r.json() : null))
    .then(p => { if (p) apply(parse(p.ui_settings?.card_style)); })
    .catch(() => { loaded = null; });  // try again on the next mount
}

function subscribe(l: () => void) {
  listeners.add(l);
  load();
  return () => { listeners.delete(l); };
}

export function useCardStyle(): CardStyle {
  return useSyncExternalStore(subscribe, () => style);
}

export async function setCardStyle(next: CardStyle): Promise<boolean> {
  const prev = style;
  apply(next);
  const ok = await request('save the card style', () => fetch('/api/platform/preferences', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ui_settings: { card_style: next } }),
  }));
  if (!ok) apply(prev);
  return ok;
}

/** Grid classes for a list of device cards on Home. */
export const CARD_GRID: Record<CardStyle, string> = {
  tile: 'grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3',
  full: 'grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4',
};
