import { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Bookmark, Check, ChevronDown, ChevronUp, History, Plus, Search, Timer, Trash2, X } from 'lucide-react';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';
import { NumberField } from '../routines/NumberField';
import { fmtDuration, fmtPace, kgTo, mTo, round, toKg, toM, useUnits, type Units } from '../../lib/units';
import {
  analysisHeadline, card, CATEGORY_TEXT, fieldInput, fmtMinutes, getJSON, healthChanged, primaryBtn, quietBtn, send, toLocalInput,
  type Exercise, type ExerciseKind, type ExerciseSession, type Workout, type WorkoutAnalysis,
} from './api';
import { Celebration } from './Celebration';
import { WorkoutAnalysisView } from './WorkoutAnalysis';
import { useNowTick } from './chartUtil';
import { SaveAsDialog, StartFrom } from './SavedWorkouts';
import { DRAFT, emptyDraft, entryFor, readDraft, templateExercises, type Draft, type DraftEntry, type DraftSet } from './workoutDraft';

const REST_KEY = 'health-rest-seconds';  // this device's rest length; 0 = no timer
const REST_CHOICES = [0, 30, 45, 60, 90, 120, 150, 180, 240, 300];
const readRest = () => { const n = Number(localStorage.getItem(REST_KEY) ?? 90); return REST_CHOICES.includes(n) ? n : 90; };

/** Ask the hub to notify this person's devices when the rest is over (the phone's own countdown
 *  pauses in the background). Quiet on failure: the countdown on screen still runs. */
function restOnHub(seconds: number | null, exercise?: string) {
  const req = seconds === null
    ? fetch('/api/health/rest-timer', { method: 'DELETE' })
    : fetch('/api/health/rest-timer', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ seconds, exercise: exercise ?? null }) });
  req.catch(() => { /* offline: the on-screen timer is enough */ });
}

/** A running rest moved by `delta` seconds: the new end and the seconds left from now. */
function shiftRest(until: number, delta: number) {
  const t = Date.now();
  const next = Math.max(t, until + delta * 1000);
  return { until: next, left: Math.round((next - t) / 1000) };
}

/** Last session's set i (or its last set), for the hints in empty boxes. */
function lastSet(e: DraftEntry, i: number) {
  const sets = e.last?.sets ?? [];
  return sets[i] ?? sets[sets.length - 1] ?? null;
}
const lastWeight = (e: DraftEntry, i: number, u: Units) => {
  const s = lastSet(e, i);
  return s?.weight_kg ? round(kgTo(s.weight_kg, u.weight), 1) : null;
};

/** Logging a workout as it happens. The draft is kept on this device, so a refresh or the phone
 *  sleeping doesn't lose it, and a failed Finish keeps it for another try (the workout's id is
 *  fixed, so a retry after a lost reply can't save it twice). Finishing asks first, then shows how
 *  it compares. */
export function WorkoutLogger({ onClose }: { onClose: () => void }) {
  const units = useUnits();
  const [draft, setDraft] = useState<Draft>(() => readDraft() ?? emptyDraft());
  const [picking, setPicking] = useState(false);
  const [pickerSearch, setPickerSearch] = useState('');
  const [confirmFinish, setConfirmFinish] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [saveAs, setSaveAs] = useState(false);
  const [result, setResult] = useState<WorkoutAnalysis | null>(null);
  const [celebrating, setCelebrating] = useState(false);
  const [restLen, setRestLen] = useState(readRest);
  const now = useNowTick(1000, !celebrating);
  const asked = useRef(new Set<string>());

  useEffect(() => {
    if (draft.entries.length || draft.notes) localStorage.setItem(DRAFT, JSON.stringify(draft));
  }, [draft]);

  const update = (key: string, f: (e: DraftEntry) => DraftEntry) =>
    setDraft(d => ({ ...d, entries: d.entries.map(e => (e.key === key ? f(e) : e)) }));

  // Last session of each exercise (for "Last time" and the hints), once per entry.
  useEffect(() => {
    for (const e of draft.entries) {
      if (e.lastLoaded || asked.current.has(e.key)) continue;
      asked.current.add(e.key);
      void (async () => {
        const hist = await getJSON<ExerciseSession[]>(`/api/health/exercises/${e.exercise_id}/history?limit=1`, 'load your last session');
        if (hist) setDraft(d => ({ ...d, entries: d.entries.map(x => (x.key === e.key ? { ...x, last: hist[0] ?? null, lastLoaded: true } : x)) }));
      })();
    }
  }, [draft.entries]);

  const addExercise = (ex: Exercise) => {
    setPicking(false);
    setDraft(d => ({ ...d, entries: [...d.entries.map(e => ({ ...e, open: false })), entryFor(ex, [{ weight: null, reps: null, done: false }], true)] }));
  };

  const sameAsLast = (e: DraftEntry) => {
    if (!e.last) return;
    if (e.kind === 'sport') {
      update(e.key, x => ({ ...x, minutes: e.last!.duration_s ? round(e.last!.duration_s / 60, 1) : null, effort: x.effort ?? e.last!.effort }));
    } else if (e.kind === 'cardio') {
      update(e.key, x => ({ ...x, distance: e.last!.distance_m ? round(mTo(e.last!.distance_m, units.distance), 2) : null,
        minutes: e.last!.duration_s ? round(e.last!.duration_s / 60, 1) : null }));
    } else {
      update(e.key, x => ({ ...x, sets: e.last!.sets.map(s => ({
        weight: s.weight_kg === null ? null : round(kgTo(s.weight_kg, units.weight), 1), reps: s.reps, done: false, warmup: !!s.warmup })) }));
    }
  };

  // Ticking a set: empty boxes take last time's numbers, and the rest timer starts.
  const toggleDone = (e: DraftEntry, i: number) => {
    const s = e.sets[i];
    const done = !s.done;
    const fill: Partial<DraftSet> = done ? {
      weight: s.weight ?? lastWeight(e, i, units),
      reps: s.reps ?? lastSet(e, i)?.reps ?? null,
    } : {};
    const rest = done && restLen > 0;
    setDraft(d => ({
      ...d,
      entries: d.entries.map(x => (x.key === e.key ? { ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, ...fill, done } : y)) } : x)),
      ...(rest ? { rest_until: Date.now() + restLen * 1000, rest_total: restLen } : {}),
    }));
    if (rest) restOnHub(restLen, e.name);
  };

  const restLeft = draft.rest_until ? Math.ceil((draft.rest_until - now) / 1000) : null;
  const adjustRest = (delta: number) => {
    if (!draft.rest_until) return;
    const { until, left } = shiftRest(draft.rest_until, delta);
    if (left < 10) { skipRest(); return; }
    setDraft(d => ({ ...d, rest_until: until, rest_total: (d.rest_total ?? left) + delta }));
    restOnHub(left);
  };
  const skipRest = () => { setDraft(d => ({ ...d, rest_until: null, rest_total: null })); restOnHub(null); };
  const restOver = restLeft !== null && restLeft <= 0 && restLeft > -5;
  useEffect(() => { if (restOver) navigator.vibrate?.([200, 100, 200]); }, [restOver]);

  const loggedSets = (e: DraftEntry) => e.sets.filter(s => s.reps !== null && s.reps > 0);
  const counted = draft.entries.filter(e => (e.kind === 'cardio' ? e.distance || e.minutes : e.kind === 'sport' ? e.minutes : loggedSets(e).length));
  const setCount = counted.reduce((a, e) => a + loggedSets(e).length, 0);
  const elapsed = Math.max(0, Math.round((now - new Date(draft.started_at).getTime()) / 1000));

  const finish = async () => {
    const body = {
      id: draft.id, started_at: draft.started_at, ended_at: new Date().toISOString(),
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone, notes: draft.notes.trim() || null,
      entries: counted.map(e => ({
        exercise_id: e.exercise_id, effort: e.effort,
        sets: loggedSets(e).map(s => ({ reps: s.reps, weight_kg: s.weight === null ? null : round(toKg(s.weight, units.weight), 3), warmup: !!s.warmup })),
        distance_m: e.kind === 'cardio' && e.distance ? round(toM(e.distance, units.distance), 1) : null,
        duration_s: e.kind !== 'strength' && e.minutes ? Math.round(e.minutes * 60) : null,
      })),
    };
    const saved = await send<Workout>('POST', '/api/health/workouts', body, 'save the workout');
    if (!saved) return false;  // the dialog and the draft stay: Finish again to retry
    localStorage.removeItem(DRAFT);
    if (draft.rest_until) restOnHub(null);
    healthChanged();
    setResult(await getJSON<WorkoutAnalysis>(`/api/health/workouts/${saved.id}/analysis`, 'compare the workout'));
    setCelebrating(true);
    return true;
  };

  const discard = () => { localStorage.removeItem(DRAFT); if (draft.rest_until) restOnHub(null); onClose(); };
  const head = analysisHeadline(result);

  return (
    <div className="space-y-3">
      <div className={`${card} flex items-center justify-between gap-3`}>
        <div className="min-w-0">
          <p className="text-xs text-neutral-500">Workout in progress</p>
          <p className="text-2xl font-semibold tabular-nums text-neutral-100">{fmtDuration(elapsed) === '–' ? '0:00' : fmtDuration(elapsed)}</p>
          <label className="mt-1 flex items-center gap-2 text-xs text-neutral-500">
            Started
            <input type="datetime-local" className="bg-transparent text-neutral-300 border-b border-neutral-800 focus:outline-none min-w-0"
              value={toLocalInput(draft.started_at)}
              onChange={e => e.target.value && setDraft(d => ({ ...d, started_at: new Date(e.target.value).toISOString() }))} />
          </label>
          <label className="mt-1 flex items-center gap-2 text-xs text-neutral-500">
            <Timer size={12} /> Rest
            <select className="bg-transparent text-neutral-300 border-b border-neutral-800 focus:outline-none" value={restLen}
              onChange={e => { const n = Number(e.target.value); setRestLen(n); localStorage.setItem(REST_KEY, String(n)); }}>
              {REST_CHOICES.map(n => <option key={n} value={n} className="bg-neutral-900">{n ? fmtDuration(n) : 'Off'}</option>)}
            </select>
          </label>
        </div>
        <div className="flex flex-col gap-2 items-end shrink-0">
          <button type="button" className={primaryBtn} disabled={counted.length === 0} onClick={() => setConfirmFinish(true)}>Finish</button>
          <button type="button" className="text-xs text-neutral-500 hover:text-red-300" onClick={() => setConfirmDiscard(true)}>Discard</button>
        </div>
      </div>

      {draft.entries.length === 0 && (
        <StartFrom onStart={d => setDraft({ ...d, id: draft.id })} />
      )}

      <div className="grid gap-3 xl:grid-cols-2 items-start">
      {draft.entries.map(e => (
        <EntryCard key={e.key} e={e} update={f => update(e.key, f)} sameAsLast={() => sameAsLast(e)} toggleDone={i => toggleDone(e, i)}
          finishExercise={() => { update(e.key, x => ({ ...x, open: false })); setPickerSearch(''); if (draft.rest_until) skipRest(); }}
          remove={() => setDraft(d => ({ ...d, entries: d.entries.filter(x => x.key !== e.key) }))} />
      ))}
      </div>

      <button type="button" onClick={() => setPicking(true)}
        className="w-full min-h-14 rounded-2xl border border-dashed border-neutral-700 text-sm text-neutral-300 hover:bg-neutral-900/60 flex items-center justify-center gap-2">
        <Plus size={18} /> Add exercise
      </button>

      <label className="block">
        <span className="block text-xs text-neutral-500 mb-1 px-1">Notes (optional)</span>
        <textarea className={`${fieldInput} min-h-16`} maxLength={5000} value={draft.notes}
          onChange={e => setDraft(d => ({ ...d, notes: e.target.value }))} placeholder="How it went, how you slept…" />
      </label>

      {draft.entries.length > 0 && (
        <button type="button" onClick={() => setSaveAs(true)} className="text-xs text-blue-300 hover:text-blue-200 inline-flex items-center gap-1.5 px-1">
          <Bookmark size={13} /> Save these exercises as a workout
        </button>
      )}

      {restLeft !== null && restLeft > -5 && (
        <div className="sticky bottom-2 z-10">
          <div role="timer" aria-live="polite" className={`rounded-2xl border px-4 py-3 flex items-center gap-3 shadow-lg backdrop-blur ${restOver
            ? 'bg-emerald-500/90 border-emerald-400 text-neutral-950' : 'bg-neutral-900/95 border-neutral-700 text-neutral-100'}`}>
            <Timer size={18} className="shrink-0" />
            <div className="flex-1 min-w-0">
              <p className="text-xs opacity-70">{restOver ? 'Rest over' : 'Rest'}</p>
              <p className="text-xl font-semibold tabular-nums leading-tight">{restOver ? 'Next set' : fmtDuration(Math.max(0, restLeft))}</p>
            </div>
            {!restOver && (
              <>
                <button type="button" onClick={() => adjustRest(-15)} className="min-h-10 px-3 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs tabular-nums">−15</button>
                <button type="button" onClick={() => adjustRest(15)} className="min-h-10 px-3 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs tabular-nums">+15</button>
              </>
            )}
            <button type="button" onClick={skipRest} aria-label={restOver ? 'Close' : 'Skip rest'}
              className={`min-h-10 px-3 rounded-lg text-xs ${restOver ? 'bg-neutral-950/20' : 'bg-neutral-800 hover:bg-neutral-700'}`}>{restOver ? <X size={14} /> : 'Skip'}</button>
          </div>
        </div>
      )}

      <ExercisePicker open={picking} onOpenChange={setPicking} onPick={addExercise} query={pickerSearch} onQueryChange={setPickerSearch} />
      <SaveAsDialog open={saveAs} onOpenChange={setSaveAs} exercises={templateExercises(draft.entries)} />
      <ConfirmDialog open={confirmFinish} onOpenChange={setConfirmFinish} title="Finish workout?"
        description={`${counted.length} exercise${counted.length === 1 ? '' : 's'}${setCount ? ` · ${setCount} set${setCount === 1 ? '' : 's'}` : ''} · ${fmtDuration(elapsed)}. Sets without reps are left out.`}
        confirmLabel="Finish" busyLabel="Saving…" onConfirm={finish} />
      <ConfirmDialog open={confirmDiscard} onOpenChange={setConfirmDiscard} title="Discard this workout?"
        description="Nothing from it will be saved." confirmLabel="Discard" destructive onConfirm={discard} />
      <Celebration open={celebrating} onOpenChange={o => { setCelebrating(o); if (!o) onClose(); }} wide
        emoji={head.emoji} title={head.title}
        subtitle={result ? `${fmtDuration(result.duration_s)} · ${result.entries.length} exercise${result.entries.length === 1 ? '' : 's'}` : 'Saved.'}>
        {result && <WorkoutAnalysisView a={result} />}
      </Celebration>
    </div>
  );
}

function EntryCard({ e, update, remove, sameAsLast, toggleDone, finishExercise }: {
  e: DraftEntry; update: (f: (e: DraftEntry) => DraftEntry) => void; remove: () => void; sameAsLast: () => void;
  toggleDone: (i: number) => void; finishExercise: () => void;
}) {
  const units = useUnits();
  const numIn = 'w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-2 text-sm text-center text-neutral-100 placeholder:text-neutral-600 focus:outline-none focus:border-neutral-600';
  const lastText = e.last ? (e.kind === 'sport'
    ? `${fmtMinutes(e.last.duration_s)}${e.last.effort ? `, effort ${e.last.effort}` : ''}`
    : e.kind === 'cardio'
    ? `${e.last.distance_m ? `${round(mTo(e.last.distance_m, units.distance), 2)} ${units.distance}` : ''}${e.last.duration_s ? ` in ${fmtDuration(e.last.duration_s)}` : ''}`
    : e.last.sets.map(s => `${s.warmup ? 'W ' : ''}${s.weight_kg ? round(kgTo(s.weight_kg, units.weight), 1) : 'BW'}×${s.reps ?? 0}`).join(', ')) : null;
  const done = e.sets.filter(s => s.reps && !s.warmup).length;
  // Working sets are numbered 1, 2, 3…; warm-ups show W and don't take a number.
  const setLabel = (i: number) => (e.sets[i].warmup ? 'W' : String(e.sets.slice(0, i + 1).filter(s => !s.warmup).length));
  return (
    <section className={card}>
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => update(x => ({ ...x, open: !x.open }))} className="flex-1 min-w-0 text-left flex items-center gap-2" aria-expanded={e.open}>
          <span className="text-sm font-medium text-neutral-100 truncate">{e.name}</span>
          {!e.open && <span className="text-xs text-neutral-500 shrink-0">{e.kind === 'cardio' ? (e.distance ? `${e.distance} ${units.distance}` : '') : e.kind === 'sport' ? (e.minutes ? `${e.minutes} min` : '') : `${done} set${done === 1 ? '' : 's'}`}</span>}
          {e.open ? <ChevronUp size={16} className="text-neutral-500 shrink-0" /> : <ChevronDown size={16} className="text-neutral-500 shrink-0" />}
        </button>
        <button type="button" onClick={remove} aria-label={`Remove ${e.name}`} className="size-9 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><Trash2 size={15} /></button>
      </div>
      {e.open && (
        <div className="mt-3 space-y-3">
          {lastText && (
            <div className="flex items-center justify-between gap-2 rounded-lg bg-neutral-950/60 px-3 py-2">
              <span className="text-xs text-neutral-400 min-w-0 truncate"><History size={12} className="inline mr-1" />Last time: {lastText}</span>
              <button type="button" onClick={sameAsLast} className="shrink-0 text-xs text-blue-300 hover:text-blue-200">Same as last time</button>
            </div>
          )}
          {e.kind === 'sport' ? (
            <label className="block">
              <span className="block text-xs text-neutral-500 mb-1">Time (minutes)</span>
              <NumberField value={e.minutes} onChange={v => update(x => ({ ...x, minutes: v }))} min={0} max={1440} className={numIn} ariaLabel="Minutes" />
            </label>
          ) : e.kind === 'cardio' ? (
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="block text-xs text-neutral-500 mb-1">Distance ({units.distance})</span>
                <NumberField value={e.distance} onChange={v => update(x => ({ ...x, distance: v }))} min={0} max={1000} className={numIn} ariaLabel="Distance" />
              </label>
              <label className="block">
                <span className="block text-xs text-neutral-500 mb-1">Time (minutes)</span>
                <NumberField value={e.minutes} onChange={v => update(x => ({ ...x, minutes: v }))} min={0} max={1440} className={numIn} ariaLabel="Minutes" />
              </label>
              {e.distance && e.minutes ? (
                <p className="col-span-2 text-xs text-neutral-400">Pace {fmtPace(e.minutes * 60 / (toM(e.distance, units.distance) / 1000), units.distance)}</p>
              ) : null}
            </div>
          ) : (
            <div>
              <div className="grid grid-cols-[2rem_1fr_1fr_2.75rem] gap-2 text-[11px] text-neutral-500 px-0.5 mb-1">
                <span>Set</span><span className="text-center">{units.weight}</span><span className="text-center">Reps</span><span />
              </div>
              <div className="space-y-1.5">
                {e.sets.map((s, i) => (
                  <div key={i} className="grid grid-cols-[2rem_1fr_1fr_2.75rem] gap-2 items-center">
                    <button type="button" aria-pressed={!!s.warmup}
                      aria-label={s.warmup ? `Warm-up set; make it a working set` : `Set ${setLabel(i)}; make it a warm-up`}
                      onClick={() => update(x => ({ ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, warmup: !y.warmup } : y)) }))}
                      className={`h-11 rounded-lg text-xs tabular-nums ${s.warmup ? 'bg-amber-500/20 text-amber-300 font-semibold' : 'text-neutral-500 hover:bg-neutral-800 hover:text-neutral-300'}`}>
                      {setLabel(i)}
                    </button>
                    <NumberField value={s.weight} min={0} max={2000} className={numIn} ariaLabel={`Set ${i + 1} weight`}
                      placeholder={lastWeight(e, i, units)?.toString() ?? (lastSet(e, i) ? 'BW' : undefined)}
                      onChange={v => update(x => ({ ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, weight: v } : y)) }))} />
                    <NumberField value={s.reps} min={0} max={1000} integer className={numIn} ariaLabel={`Set ${i + 1} reps`}
                      placeholder={lastSet(e, i)?.reps?.toString()}
                      onChange={v => update(x => ({ ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, reps: v } : y)) }))} />
                    <button type="button" aria-label={s.done ? `Set ${i + 1} done` : `Mark set ${i + 1} done`} aria-pressed={s.done}
                      onClick={() => toggleDone(i)}
                      className={`size-11 rounded-lg flex items-center justify-center ${s.done ? 'bg-emerald-500 text-neutral-950' : 'bg-neutral-800 text-neutral-500 hover:bg-neutral-700'}`}>
                      <Check size={18} strokeWidth={3} />
                    </button>
                  </div>
                ))}
              </div>
              <div className="mt-2 flex gap-2">
                <button type="button" className="flex-1 min-h-10 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs text-neutral-200 flex items-center justify-center gap-1"
                  onClick={() => update(x => ({ ...x, sets: [...x.sets, { ...(x.sets[x.sets.length - 1] ?? { weight: null, reps: null }), done: false, warmup: false }] }))}>
                  <Plus size={14} /> Add set
                </button>
                {e.sets.length > 1 && (
                  <button type="button" className="min-h-10 px-3 rounded-lg text-xs text-neutral-500 hover:text-neutral-300 hover:bg-neutral-800"
                    onClick={() => update(x => ({ ...x, sets: x.sets.slice(0, -1) }))}>Remove last</button>
                )}
              </div>
              <p className="mt-1.5 text-[11px] text-neutral-500">Tap a set number to mark it a warm-up (W): it’s logged but doesn’t count towards records or muscles.</p>
            </div>
          )}
          <div>
            <span className="block text-xs text-neutral-500 mb-1">{e.kind === 'sport' ? 'Effort' : 'RPE'} (1 easy – 10 all-out)</span>
            <div className="grid grid-cols-10 gap-1" role="radiogroup" aria-label="RPE">
              {Array.from({ length: 10 }, (_, i) => i + 1).map(n => (
                <button key={n} type="button" role="radio" aria-checked={e.effort === n}
                  onClick={() => update(x => ({ ...x, effort: x.effort === n ? null : n }))}
                  className={`min-h-9 rounded-md text-xs tabular-nums ${e.effort === n ? 'bg-blue-600 text-white' : 'bg-neutral-950 border border-neutral-800 text-neutral-400 hover:bg-neutral-800'}`}>
                  {n}
                </button>
              ))}
            </div>
          </div>
          <button type="button" onClick={finishExercise}
            className="w-full min-h-10 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-200 flex items-center justify-center gap-1.5">
            <Check size={14} strokeWidth={3} /> Finish exercise
          </button>
        </div>
      )}
    </section>
  );
}

/** Search your exercises (recent first), or add a new one. */
export function ExercisePicker({ open, onOpenChange, onPick, query, onQueryChange }: {
  open: boolean; onOpenChange: (o: boolean) => void; onPick: (e: Exercise) => void;
  /** Optional: the search text, kept by the caller (the logger clears it on "Finish exercise"). */
  query?: string; onQueryChange?: (q: string) => void;
}) {
  const [list, setList] = useState<Exercise[] | null>(null);
  const [recent, setRecent] = useState<string[]>([]);
  const [ownQ, setOwnQ] = useState('');
  const q = query ?? ownQ;
  const setQ = onQueryChange ?? setOwnQ;
  const [adding, setAdding] = useState(false);
  const [newKind, setNewKind] = useState<ExerciseKind>('strength');
  const [newCat, setNewCat] = useState('push');

  useEffect(() => {
    if (!open) return;
    let alive = true;
    (async () => {
      const [ex, ws] = await Promise.all([
        getJSON<Exercise[]>('/api/health/exercises', 'load your exercises'),
        getJSON<Workout[]>('/api/health/workouts?days=60', 'load recent workouts'),
      ]);
      if (!alive) return;
      if (ex) setList(ex);
      if (ws) setRecent([...new Set(ws.flatMap(w => w.entries.map(e => e.exercise_id)))]);
    })();
    return () => { alive = false; };
  }, [open]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const all = (list ?? []).filter(e => !needle || e.name.toLowerCase().includes(needle));
    const rank = (e: Exercise) => { const i = recent.indexOf(e.id); return i === -1 ? 1e6 : i; };
    return [...all].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  }, [list, q, recent]);
  const exact = (list ?? []).some(e => e.name.toLowerCase() === q.trim().toLowerCase());

  const create = async () => {
    const ex = await send<Exercise>('POST', '/api/health/exercises', {
      name: q.trim(), kind: newKind, category: newKind === 'strength' ? newCat : newKind,
    }, 'add that exercise');
    if (ex) { toast.success(`${ex.name} added to your exercises`); setAdding(false); setQ(''); onPick(ex); }
  };

  return (
    <Dialog open={open} onOpenChange={o => { if (!o) { setQ(''); setAdding(false); } onOpenChange(o); }}>
      <DialogContent className="max-w-lg">
        <DialogTitle>Add exercise</DialogTitle>
        <DialogDescription className="sr-only">Search your exercises or add a new one.</DialogDescription>
        <div className="relative mt-4">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-neutral-500" />
          <input className={`${fieldInput} pl-9`} placeholder="Search or type a new one" value={q} autoFocus onChange={e => { setQ(e.target.value); setAdding(false); }} />
        </div>
        {q.trim() && !exact && (
          adding ? (
            <div className="mt-3 rounded-xl border border-neutral-800 p-3 space-y-3">
              <p className="text-sm text-neutral-200">New: <span className="font-medium">{q.trim()}</span></p>
              <div className="flex gap-2">
                {(['strength', 'cardio', 'sport'] as const).map(k => (
                  <button key={k} type="button" onClick={() => setNewKind(k)}
                    className={`flex-1 min-h-10 rounded-lg text-xs ${newKind === k ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300'}`}>
                    {k === 'strength' ? 'Strength' : k === 'cardio' ? 'Cardio' : 'Sport / activity'}
                  </button>
                ))}
              </div>
              {newKind === 'strength' && (
                <div className="flex flex-wrap gap-1.5">
                  {['push', 'pull', 'legs', 'core', 'full_body'].map(c => (
                    <button key={c} type="button" onClick={() => setNewCat(c)}
                      className={`min-h-9 px-3 rounded-lg text-xs ${newCat === c ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300'}`}>
                      {CATEGORY_TEXT[c]}
                    </button>
                  ))}
                </div>
              )}
              <button type="button" className={`${dialogButton.primary} w-full`} onClick={create}>Add and use it</button>
            </div>
          ) : (
            <button type="button" onClick={() => setAdding(true)} className="mt-3 w-full text-left text-sm text-blue-300 hover:text-blue-200 flex items-center gap-1.5">
              <Plus size={15} /> Add “{q.trim()}” as a new exercise
            </button>
          )
        )}
        <ul className="mt-3 max-h-[50dvh] overflow-y-auto -mx-2">
          {list === null && <li className="px-2 py-3 text-sm text-neutral-500">Loading…</li>}
          {shown.map(e => (
            <li key={e.id}>
              <button type="button" onClick={() => onPick(e)} className="w-full text-left px-2 py-2.5 rounded-lg hover:bg-neutral-800/60 flex items-center justify-between gap-2">
                <span className="text-sm text-neutral-100 truncate">{e.name}</span>
                <span className="text-[11px] text-neutral-500 shrink-0">{recent.includes(e.id) ? 'Recent · ' : ''}{e.kind === 'sport' ? 'Sport' : CATEGORY_TEXT[e.category ?? ''] ?? e.kind}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="mt-4 flex"><button type="button" className={quietBtn + ' flex-1'} onClick={() => onOpenChange(false)}><X size={14} className="inline mr-1" />Close</button></div>
      </DialogContent>
    </Dialog>
  );
}
