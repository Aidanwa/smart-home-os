import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { BellOff, BellRing, ChevronDown, Plus, RotateCcw, Send, X } from 'lucide-react';
import { ConfirmDialog } from '../ui/dialog';
import { DayChips } from '../routines/TriggerFields';
import { describeDays } from '../routines/types';
import { card, fieldInput, quietBtn, sectionTitle, send } from './api';
import { clock, useReminders, type Reminder, type Settings } from './reminders';

/** Ready-made reminders (health/reminders.py on the hub): each is a routine underneath, edited here
 *  with a simple form. Changes save as they're made. */

const MAX_TIMES = 3;
const SAVE_DELAY_MS = 700;

function whenNext(iso: string): string {
  const d = new Date(iso);
  const day = new Date(d); day.setHours(0, 0, 0, 0);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const diff = Math.round((day.getTime() - today.getTime()) / 86400000);
  const t = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  if (diff === 0) return `${d.getHours() >= 17 ? 'tonight' : 'today'} at ${t}`;
  if (diff === 1) return `tomorrow at ${t}`;
  return `${d.toLocaleDateString(undefined, { weekday: 'long' })} at ${t}`;
}

function summary(s: Settings): string {
  return `${s.times.map(clock).join(', ')} · ${describeDays(s.days).toLowerCase()}`;
}

const HEALTH_HELP = '{health:open_tasks} is what’s left today, {health:workouts} is this week’s count, {health:cardio} is this week’s cardio minutes, {health:recap} is the week in one line.';

/** base and help let the To-do tab reuse this (todos/reminders.py). */
export function HealthReminders({ base = '/api/health/reminders', help = HEALTH_HELP }: { base?: string; help?: string } = {}) {
  const { list, setList } = useReminders(base);
  const loaded = !!list;

  // #health/settings/reminders (the bell on Today) scrolls here once it's drawn.
  useEffect(() => {
    if (loaded && window.location.hash.endsWith('/reminders')) document.getElementById('reminders')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [loaded]);

  const replace = (r: Reminder) => setList(l => l && { ...l, reminders: l.reminders.map(x => (x.key === r.key ? r : x)) });

  if (!list) return <section className={card} aria-busy="true"><h2 className={sectionTitle}>Reminders</h2><div className="mt-3 h-24 rounded-xl bg-neutral-900/60 animate-pulse" /></section>;

  return (
    <section className={card} id="reminders">
      <h2 className={sectionTitle}>Reminders</h2>
      <p className="text-xs text-neutral-500 mt-1">A notification when something’s still to do, and only then. Only you can see these.</p>
      {list.devices === 0 && (
        <div className="mt-3 flex flex-col sm:flex-row sm:items-center gap-3 rounded-xl border border-amber-900/60 bg-amber-950/30 p-3">
          <BellOff size={18} className="text-amber-300 shrink-0" />
          <p className="flex-1 text-sm text-amber-100">Notifications aren’t on for any of your devices, so reminders won’t arrive.</p>
          <a href="#settings/notifications" className={`${quietBtn} inline-flex items-center justify-center shrink-0`}>Turn on notifications</a>
        </div>
      )}
      <ul className="mt-2 divide-y divide-neutral-800/70">
        {list.reminders.map(r => <ReminderRow key={r.key} r={r} base={base} help={help} onSaved={replace} />)}
      </ul>
    </section>
  );
}

function ReminderRow({ r, base, help, onSaved }: { r: Reminder; base: string; help: string; onSaved: (r: Reminder) => void }) {
  const [s, setS] = useState<Settings>(r.settings);
  const [showMessage, setShowMessage] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | null>(null);
  const latest = useRef(s);

  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);

  const save = async (enabled: boolean, settings: Settings, opts: { reset?: boolean; quiet?: boolean } = {}) => {
    const res = await send<Reminder>('PUT', `${base}/${r.key}`, { enabled, ...settings, reset: !!opts.reset }, `save the ${r.title.toLowerCase()} reminder`);
    if (!res) return null;
    onSaved(res);
    if (!opts.quiet) {
      toast.success(res.enabled ? `${r.title} reminder on` : `${r.title} reminder off`,
        res.enabled && res.next_at ? { description: `Next: ${whenNext(res.next_at)}, if needed.` } : undefined);
    }
    return res;
  };

  /** Edits save a moment after the last change, so typing a time or message isn't a request per key. */
  const edit = (next: Settings) => {
    setS(next);
    latest.current = next;
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(async () => {
      timer.current = null;
      const res = await save(true, latest.current, { quiet: true });
      if (res) toast.success('Saved', { id: `reminder-${r.key}`, description: res.next_at ? `Next: ${whenNext(res.next_at)}, if needed.` : undefined });
    }, SAVE_DELAY_MS);
  };

  const toggle = async () => {
    setBusy(true);
    await save(!r.enabled, s);
    setBusy(false);
  };

  const test = async () => {
    setBusy(true);
    const ok = await send('POST', `${base}/${r.key}/test`, undefined, 'send a test');
    setBusy(false);
    if (ok) toast.success('Sent', { description: 'It should arrive on your devices in a moment.' });
  };

  const reset = async () => {
    const res = await save(r.enabled, r.defaults, { reset: true, quiet: true });
    if (!res) return false;
    setS(res.settings);
    latest.current = res.settings;
    toast.success(`${r.title} reminder reset`);
  };

  const on = r.state === 'on';
  const canTurnOn = !r.needs || r.enabled;

  return (
    <li className="py-3">
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            {on ? <BellRing size={16} className="text-blue-300 shrink-0" /> : <BellOff size={16} className="text-neutral-600 shrink-0" />}
            <h3 className="text-sm font-medium text-neutral-100">{r.title}</h3>
          </div>
          <p className="text-xs text-neutral-500 mt-0.5">
            {r.about}
            {r.state === 'off' && !r.needs && <span className="text-neutral-600"> · {summary(s)}</span>}
          </p>
          {r.needs && !r.enabled && <p className="text-xs text-amber-300/90 mt-1">{r.needs}</p>}
          {on && r.next_at && <p className="text-xs text-neutral-400 mt-1">Next: {whenNext(r.next_at)}, if needed</p>}
        </div>
        {r.state !== 'custom' && (
          <button type="button" role="switch" aria-checked={r.enabled} aria-label={`${r.title} reminder`} disabled={busy || !canTurnOn} onClick={toggle}
            className="h-11 -my-2.5 px-1.5 flex items-center shrink-0 disabled:opacity-40">
            <span className={`relative inline-flex h-6 w-11 rounded-full transition-colors ${r.enabled ? 'bg-blue-600' : 'bg-neutral-700'}`}>
              <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-transform ${r.enabled ? 'translate-x-5' : 'translate-x-0.5'}`} />
            </span>
          </button>
        )}
      </div>

      {r.state === 'custom' && (
        <div className="mt-2 rounded-xl border border-neutral-800 bg-neutral-950/50 p-3">
          <p className="text-sm text-neutral-300">Changed on the Routines page{r.enabled ? '' : ' (turned off there)'}, so it can’t be edited here.</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <a href={`#routines/history/${r.routine_id}`} className={`${quietBtn} inline-flex items-center`}>Open in Routines</a>
            <button type="button" className={`${quietBtn} inline-flex items-center gap-2`} onClick={() => setConfirmReset(true)}><RotateCcw size={16} /> Reset</button>
          </div>
          <ConfirmDialog open={confirmReset} onOpenChange={setConfirmReset} title={`Reset the ${r.title.toLowerCase()} reminder?`}
            description="Your changes from the Routines page are replaced with the standard reminder, which you can then edit here."
            confirmLabel="Reset" onConfirm={reset} />
        </div>
      )}

      {on && (
        <div className="mt-3 space-y-3 pl-6">
          <div>
            <span className="block text-xs font-medium text-neutral-400 mb-1">At</span>
            <div className="flex flex-wrap items-center gap-2">
              {s.times.map((t, i) => (
                <div key={i} className="flex items-center rounded-lg border border-neutral-800 bg-neutral-950">
                  <input type="time" aria-label={`Time ${i + 1}`} value={t} className="bg-transparent px-3 py-2 text-sm text-neutral-100 focus:outline-none"
                    onChange={e => e.target.value && edit({ ...s, times: s.times.map((x, j) => (j === i ? e.target.value.slice(0, 5) : x)) })} />
                  {s.times.length > 1 && (
                    <button type="button" aria-label={`Remove ${clock(t)}`} className="size-9 flex items-center justify-center text-neutral-500 hover:text-red-400"
                      onClick={() => edit({ ...s, times: s.times.filter((_, j) => j !== i) })}><X size={14} /></button>
                  )}
                </div>
              ))}
              {s.times.length < MAX_TIMES && (
                <button type="button" className="min-h-10 px-3 rounded-lg text-xs text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1"
                  onClick={() => edit({ ...s, times: [...s.times, nextFree(s.times)] })}><Plus size={14} /> Add a time</button>
              )}
            </div>
          </div>
          <div>
            <span className="block text-xs font-medium text-neutral-400 mb-1">On</span>
            <DayChips days={s.days} onChange={days => edit({ ...s, days })} />
          </div>
          <div>
            <button type="button" aria-expanded={showMessage} onClick={() => setShowMessage(v => !v)}
              className="min-h-10 -ml-1 px-1 text-xs font-medium text-neutral-400 hover:text-neutral-200 inline-flex items-center gap-1">
              <ChevronDown size={14} className={`transition-transform ${showMessage ? 'rotate-180' : ''}`} /> Message
            </button>
            {showMessage && (
              <div className="space-y-1">
                <input className={fieldInput} maxLength={300} value={s.message} aria-label="Message"
                  onChange={e => edit({ ...s, message: e.target.value })} />
                <p className="text-[11px] text-neutral-500">
                  {help} Empty uses “{r.defaults.message}”.
                </p>
              </div>
            )}
          </div>
          <button type="button" className={`${quietBtn} inline-flex items-center gap-2`} disabled={busy} onClick={test}><Send size={16} /> Send a test</button>
        </div>
      )}
    </li>
  );
}

/** A sensible extra time not already in the list: mid-afternoon first, so there's still time to act. */
function nextFree(times: string[]): string {
  return ['15:00', '12:00', '18:00', '09:00', '20:00'].find(t => !times.includes(t)) ?? '12:00';
}
