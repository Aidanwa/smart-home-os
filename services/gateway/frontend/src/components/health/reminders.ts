import { useEffect, useState } from 'react';
import type { Day } from '../routines/types';
import { getJSON, HEALTH_CHANGED } from './api';

/** Ready-made health reminders (/api/health/reminders, health/reminders.py on the hub). */

export interface Settings { times: string[]; days: Day[] | null; message: string }
export interface Reminder {
  key: string; title: string; about: string; needs: string | null;
  state: 'off' | 'on' | 'custom'; enabled: boolean; routine_id: string | null;
  settings: Settings; defaults: Settings; next_at: string | null;
}
export interface List { devices: number; reminders: Reminder[] }

export function clock(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  return `${h % 12 || 12}${m ? `:${String(m).padStart(2, '0')}` : ''} ${h < 12 ? 'am' : 'pm'}`;
}

/** The reminder list, reloaded when health settings change (a new goal can unlock one). */
export function useReminders() {
  const [list, setList] = useState<List | null>(null);
  useEffect(() => {
    let alive = true;
    const run = async () => {
      const l = await getJSON<List>('/api/health/reminders', 'load your reminders');
      if (alive && l) setList(l);
    };
    void run();
    window.addEventListener(HEALTH_CHANGED, run);
    return () => { alive = false; window.removeEventListener(HEALTH_CHANGED, run); };
  }, []);
  return { list, setList };
}

