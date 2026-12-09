import { useEffect, useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import { ChevronLeft, ChevronRight, SlidersHorizontal, Trophy } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { fmtDistance, fmtPace, fmtWeight, kgTo, round, useUnits, type Units } from '../../lib/units';
import { card, dayLabel, fmtMinutes, getJSON, primaryBtn, quietBtn, sectionTitle, send, type DayStatus } from './api';
import { DayDot } from './TodayView';
import { weekLabel, type LineKey, type Recap, type RecapRecord } from './recap';

/** #health/recap[/<monday>]: one week's recap, a week at a time, showing the lines this person picked
 *  (Customize), with the rest a tap away. */

const PR_TEXT: Record<string, string> = {
  e1rm: 'best estimated max', top_weight: 'heaviest', volume: 'most volume', reps: 'most reps',
  pace: 'fastest pace', distance: 'longest distance', duration: 'longest session',
};

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

/** "+1.2 lb", "−300 mg": the difference from last week, or null when there's nothing to compare. */
function diff(now: number | null | undefined, before: number | null | undefined, fmt: (v: number) => string): string | null {
  if (now === null || now === undefined || before === null || before === undefined) return null;
  const d = now - before;
  if (Math.abs(d) < 1e-9) return 'same as last week';
  return `${d > 0 ? '+' : '−'}${fmt(Math.abs(d))} on last week`;
}

export function RecapView({ week, go }: { week: string | null; go: (path: string) => void }) {
  const units = useUnits();
  const [r, setR] = useState<Recap | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [customize, setCustomize] = useState(false);

  useEffect(() => {
    let alive = true;
    void getJSON<Recap>(`/api/health/recap${week ? `?week=${week}` : ''}`, 'load the recap').then(x => { if (alive && x) setR(x); });
    return () => { alive = false; };
  }, [week]);

  if (!r) return <div className="space-y-3" aria-busy="true">{[0, 1, 2].map(i => <div key={i} className="h-24 rounded-2xl bg-neutral-900/60 animate-pulse" />)}</div>;

  const shown = r.options.filter(o => r.lines.includes(o.key) && r[o.key]);
  const hidden = r.options.filter(o => !r.lines.includes(o.key) && r[o.key]);
  const empty = r.options.filter(o => r.lines.includes(o.key) && !r[o.key]);
  const visible = showAll ? [...shown, ...hidden] : shown;

  return (
    <div className="space-y-4 max-w-3xl">
      <div className="flex items-center gap-2">
        <button type="button" aria-label="Week before" onClick={() => go(`recap/${r.prev_week}`)}
          className="size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900"><ChevronLeft size={20} /></button>
        <p className="flex-1 text-center text-sm font-medium text-neutral-200">
          {weekLabel(r.week, r.end)}{r.in_progress && <span className="text-neutral-500 font-normal"> · so far</span>}
        </p>
        <button type="button" aria-label="Week after" disabled={!r.next_week} onClick={() => r.next_week && go(`recap/${r.next_week}`)}
          className="size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900 disabled:opacity-30 disabled:hover:bg-transparent"><ChevronRight size={20} /></button>
      </div>

      <section className={card}>
        <div className="flex items-start justify-between gap-3">
          <h2 className={sectionTitle}>Your week</h2>
          <button type="button" onClick={() => setCustomize(true)}
            className="-mt-2 -mr-2 min-h-9 px-2 inline-flex items-center gap-1.5 rounded-lg text-xs text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/60">
            <SlidersHorizontal size={14} /> Customize
          </button>
        </div>
        <p className="mt-2 text-lg text-neutral-100 leading-snug">{r.headline}</p>
      </section>

      {visible.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2">
          {visible.map(o => <Line key={o.key} k={o.key} label={o.label} r={r} units={units} />)}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-neutral-500">
        {hidden.length > 0 && (
          <button type="button" className="min-h-10 hover:text-neutral-300" onClick={() => setShowAll(v => !v)}>
            {showAll ? 'Show only my lines' : `Show everything (${hidden.length} more)`}
          </button>
        )}
        {empty.length > 0 && <span>Nothing logged: {empty.map(o => o.label.toLowerCase()).join(', ')}</span>}
      </div>

      <CustomizeDialog open={customize} onOpenChange={setCustomize} r={r} onSaved={lines => setR(x => x && { ...x, lines })} />
    </div>
  );
}

function Line({ k, label, r, units }: { k: LineKey; label: string; r: Recap; units: Units }) {
  const wide = k === 'records' || k === 'tasks';
  let value: ReactNode = null, sub: ReactNode = null, extra: ReactNode = null;
  if (k === 'workouts' && r.workouts) {
    const w = r.workouts;
    value = w.goal ? `${w.count} of ${w.goal}` : String(w.count);
    sub = [w.cardio_m > 0 ? `${fmtDistance(w.cardio_m, units.distance)} cardio` : null,
      w.active_min ? `${fmtMinutes(w.active_min * 60)} active` : null, `${w.prev} last week`].filter(Boolean).join(' · ');
    if (w.sports?.length) {
      extra = (
        <p className="mt-1 text-xs text-neutral-400">
          {w.sports.map(sp => `${sp.name}${sp.times > 1 ? ` ×${sp.times}` : ''} (${fmtMinutes(sp.min * 60)})`).join(' · ')}
        </p>
      );
    }
  } else if (k === 'cardio' && r.cardio) {
    const c = r.cardio;
    value = c.goal ? `${c.min} of ${c.goal} min` : `${c.min} min`;
    sub = [c.hard_min ? `${c.hard_min} min hard (counted double)` : null, `${c.prev} last week`].filter(Boolean).join(' · ');
  } else if (k === 'records' && r.records) {
    value = plural(r.records.length, 'record');
    extra = (
      <ul className="mt-2 divide-y divide-neutral-800/70">
        {r.records.map(rec => <RecordRow key={rec.exercise} rec={rec} units={units} />)}
      </ul>
    );
  } else if (k === 'weight' && r.weight) {
    value = fmtWeight(r.weight.avg_kg, units.weight);
    sub = [`average of ${plural(r.weight.days, 'weigh-in')}`,
      diff(r.weight.avg_kg, r.weight.prev_avg_kg, v => `${round(kgTo(v, units.weight), 1)} ${units.weight}`)].filter(Boolean).join(' · ');
  } else if (k === 'tasks' && r.tasks) {
    value = `${r.tasks.done} of ${plural(r.tasks.judged, 'day')} done`;
    extra = (
      <div className="mt-3 grid grid-cols-7 gap-1">
        {r.tasks.days.map(d => (
          <div key={d.date} className="flex flex-col items-center gap-1">
            <span className="text-[11px] text-neutral-500">{dayLabel(d.date)}</span>
            <DayDot status={d.status as DayStatus} />
          </div>
        ))}
      </div>
    );
  } else if (k === 'caffeine' && r.caffeine) {
    value = `${Math.round(r.caffeine.avg_mg)} mg a day`;
    sub = [`on ${plural(r.caffeine.days, 'day')} logged`, diff(r.caffeine.avg_mg, r.caffeine.prev_avg_mg, v => `${Math.round(v)} mg`)].filter(Boolean).join(' · ');
  } else if (k === 'alcohol' && r.alcohol) {
    value = plural(r.alcohol.total, 'drink');
    sub = [`${plural(r.alcohol.free_days, 'alcohol-free day')}`, `${r.alcohol.prev_total} last week`].join(' · ');
  } else if (k === 'water' && r.water) {
    const w = r.water;
    value = `${round(w.avg, 1)} glasses a day`;
    sub = [`on ${plural(w.days, 'day')}`, w.goal ? `goal met on ${plural(w.goal_days, 'day')}` : null,
      diff(w.avg, w.prev, v => `${round(v, 1)} glasses`)].filter(Boolean).join(' · ');
  } else if (k === 'steps' && r.steps) {
    value = `${Math.round(r.steps.avg).toLocaleString()} a day`;
    sub = [`on ${plural(r.steps.days, 'day')}`, diff(r.steps.avg, r.steps.prev, v => Math.round(v).toLocaleString())].filter(Boolean).join(' · ');
  } else if (k === 'outside' && r.outside) {
    value = `${Math.round(r.outside.avg_min)} min a day`;
    sub = [`on ${plural(r.outside.days, 'day')}`, diff(r.outside.avg_min, r.outside.prev, v => `${Math.round(v)} min`)].filter(Boolean).join(' · ');
  } else if (k === 'mood' && r.mood) {
    value = `${r.mood.avg.toFixed(1)} / 5`;
    sub = [`from ${plural(r.mood.days, 'day')}`, diff(r.mood.avg, r.mood.prev, v => v.toFixed(1))].filter(Boolean).join(' · ');
  } else if (k === 'sleep' && r.sleep) {
    value = `${(r.sleep.avg_min / 60).toFixed(1)} h a night`;
    sub = [`${plural(r.sleep.days, 'night')}`, diff(r.sleep.avg_min, r.sleep.prev, v => `${Math.round(v)} min`)].filter(Boolean).join(' · ');
  }
  return (
    <section className={`${card} ${wide ? 'sm:col-span-2' : ''}`}>
      <h3 className={sectionTitle}>{label}</h3>
      <p className="mt-1.5 text-xl font-medium text-neutral-100">{value}</p>
      {sub && <p className="mt-0.5 text-xs text-neutral-500">{sub}</p>}
      {extra}
    </section>
  );
}

function RecordRow({ rec, units }: { rec: RecapRecord; units: Units }) {
  const what = rec.kind === 'sport' ? [rec.duration_s ? fmtMinutes(rec.duration_s) : null] : rec.kind === 'cardio'
    ? [rec.distance_m ? fmtDistance(rec.distance_m, units.distance) : null, rec.pace_s_per_km ? fmtPace(rec.pace_s_per_km, units.distance) : null]
    : [rec.top_weight_kg ? `${fmtWeight(rec.top_weight_kg, units.weight)}${rec.best_set_reps ? ` × ${rec.best_set_reps}` : ''}` : rec.best_set_reps ? `${rec.best_set_reps} reps` : null];
  return (
    <li className="py-2 flex items-start gap-3">
      <Trophy size={16} className="text-amber-300 mt-0.5 shrink-0" />
      <div className="min-w-0">
        <p className="text-sm text-neutral-100">{rec.exercise} <span className="text-neutral-500">· {dayLabel(rec.date)}</span></p>
        <p className="text-xs text-neutral-400">{[...what.filter(Boolean), rec.prs.map(p => PR_TEXT[p] ?? p).join(', ')].join(' · ')}</p>
      </div>
    </li>
  );
}

function CustomizeDialog({ open, onOpenChange, r, onSaved }: {
  open: boolean; onOpenChange: (o: boolean) => void; r: Recap; onSaved: (lines: LineKey[]) => void;
}) {
  const [lines, setLines] = useState<LineKey[]>(r.lines);
  const [saving, setSaving] = useState(false);
  const same = (a: LineKey[], b: LineKey[]) => a.length === b.length && a.every(x => b.includes(x));
  const presets: [string, LineKey[]][] = [['Minimal', r.presets.minimal], ['Standard', r.presets.standard], ['Everything', r.presets.everything]];

  const save = async () => {
    setSaving(true);
    const res = await send<{ lines: LineKey[] }>('PUT', '/api/health/recap/lines', { lines }, 'save the recap');
    setSaving(false);
    if (!res) return;
    onSaved(res.lines);
    onOpenChange(false);
    toast.success('Recap updated', { description: 'The Sunday notification uses these too.' });
  };

  return (
    <Dialog open={open} onOpenChange={o => { if (o) setLines(r.lines); onOpenChange(o); }}>
      <DialogContent className="max-w-md">
        <DialogTitle>What the recap shows</DialogTitle>
        <DialogDescription>Used on the recap, the card on Today and the notification. Lines with nothing logged that week are left out.</DialogDescription>
        <div className="mt-3 flex gap-1.5" role="group" aria-label="Presets">
          {presets.map(([name, keys]) => (
            <button key={name} type="button" onClick={() => setLines(keys)} aria-pressed={same(lines, keys)}
              className={`min-h-9 px-3.5 rounded-full text-sm transition-colors ${same(lines, keys)
                ? 'bg-neutral-100 text-neutral-900 font-medium' : 'bg-neutral-900 border border-neutral-800 text-neutral-400 hover:text-neutral-200'}`}>
              {name}
            </button>
          ))}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-x-3">
          {r.options.map(o => (
            <label key={o.key} className="flex items-center gap-3 min-h-11">
              <input type="checkbox" className="size-5 accent-blue-500" checked={lines.includes(o.key)}
                onChange={() => setLines(l => (l.includes(o.key) ? l.filter(x => x !== o.key) : r.options.map(x => x.key).filter(x => x === o.key || l.includes(x))))} />
              <span className="text-sm text-neutral-200">{o.label}</span>
            </label>
          ))}
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className={quietBtn} onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="button" className={primaryBtn} disabled={saving || lines.length === 0} onClick={save}>{saving ? 'Saving…' : 'Save'}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
