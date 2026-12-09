import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { toast } from 'sonner';
import { Bookmark, Check, ChevronDown, ChevronUp, Link2, Plus, Search, Timer, Trash2, X } from 'lucide-react';
import {
  DndContext, DragOverlay, MouseSensor, TouchSensor, closestCenter, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent, type Modifier,
} from '@dnd-kit/core';
import { SortableContext, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';
import { NumberField } from '../routines/NumberField';
import { fmtDuration, fmtPace, kgTo, mTo, round, toKg, toM, useUnits, type Units } from '../../lib/units';
import {
  analysisHeadline, card, CATEGORY_TEXT, fieldInput, getJSON, healthChanged, primaryBtn, quietBtn, send, toLocalInput,
  type Exercise, type ExerciseKind, type ExerciseSession, type Workout, type WorkoutAnalysis, type WorkoutSet,
} from './api';
import { Celebration } from './Celebration';
import { WorkoutAnalysisView } from './WorkoutAnalysis';
import { useNowTick } from './chartUtil';
import { effortHint } from './effort';
import { SaveAsDialog, StartFrom } from './SavedWorkouts';
import {
  DRAFT, emptyDraft, entryFor, groupSets, moveTo, readDraft, removeAt, supersetStart, templateExercises,
  type Draft, type DraftEntry, type DraftSet,
} from './workoutDraft';

const REST_KEY = 'health-rest-seconds';  // this device's rest length; 0 = no timer
const REST_CHOICES = [0, 30, 45, 60, 90, 120, 150, 180, 240, 300];
const readRest = () => { const n = Number(localStorage.getItem(REST_KEY) ?? 90); return REST_CHOICES.includes(n) ? n : 90; };
const HOLD_MS = 300;  // press and hold an exercise's name this long to drag it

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

/** Last session's set i (or its last set) with its drops, for the hints in empty boxes. */
function lastGroup(e: DraftEntry, i: number) {
  const g = groupSets(e.last?.sets ?? []);
  return g[i] ?? g[g.length - 1] ?? null;
}
const lastSet = (e: DraftEntry, i: number) => lastGroup(e, i)?.set ?? null;
function lastDrop(e: DraftEntry, i: number, j: number) {
  const d = lastGroup(e, i)?.drops ?? [];
  return d[j] ?? d[d.length - 1] ?? null;
}
const shownWeight = (s: WorkoutSet | null, u: Units) => (s?.weight_kg ? round(kgTo(s.weight_kg, u.weight), 1) : null);
const weightHint = (s: WorkoutSet | null, u: Units) => shownWeight(s, u)?.toString() ?? (s ? 'BW' : undefined);

const verticalOnly: Modifier = ({ transform }) => ({ ...transform, x: 0 });

/** Logging a workout as it happens. The draft is kept on this device, so a refresh or the phone
 *  sleeping doesn't lose it, and a failed Finish keeps it for another try (the workout's id is
 *  fixed, so a retry after a lost reply can't save it twice). Finishing asks first, then shows how
 *  it compares. Hold an exercise's name to drag it; the link between two exercises makes them a
 *  superset (no rest after the upper one's sets, one Finish button for the lot). */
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
  const [dragging, setDragging] = useState<string | null>(null);
  const dragEnded = useRef(0);
  const now = useNowTick(1000, !celebrating);
  const asked = useRef(new Set<string>());
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { delay: HOLD_MS, tolerance: 5 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: HOLD_MS, tolerance: 8 } }),
  );

  useEffect(() => {
    if (draft.entries.length || draft.notes) localStorage.setItem(DRAFT, JSON.stringify(draft));
  }, [draft]);

  const update = (key: string, f: (e: DraftEntry) => DraftEntry) =>
    setDraft(d => ({ ...d, entries: d.entries.map(e => (e.key === key ? f(e) : e)) }));

  // Last session of each exercise (for the greyed hints and last RPE), once per entry.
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

  // Ticking a set: empty boxes (its drops' too) take last time's numbers, and the rest timer starts,
  // unless the exercise leads into the next one of a superset.
  const toggleDone = (e: DraftEntry, i: number) => {
    const s = e.sets[i];
    const done = !s.done;
    const fill: Partial<DraftSet> = done ? {
      weight: s.weight ?? shownWeight(lastSet(e, i), units),
      reps: s.reps ?? lastSet(e, i)?.reps ?? null,
      ...(s.drops?.length ? { drops: s.drops.map((x, j) => ({
        weight: x.weight ?? shownWeight(lastDrop(e, i, j), units),
        reps: x.reps ?? lastDrop(e, i, j)?.reps ?? null,
      })) } : {}),
    } : {};
    const rest = done && restLen > 0 && !e.superset_next;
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
  const isCounted = (e: DraftEntry) => !!(e.kind === 'cardio' ? e.distance || e.minutes : e.kind === 'sport' ? e.minutes : loggedSets(e).length);
  const counted = draft.entries.filter(isCounted);
  const setCount = counted.reduce((a, e) => a + loggedSets(e).length, 0);
  const elapsed = Math.max(0, Math.round((now - new Date(draft.started_at).getTime()) / 1000));

  const finish = async () => {
    const kg = (w: number | null) => (w === null ? null : round(toKg(w, units.weight), 3));
    const body = {
      id: draft.id, started_at: draft.started_at, ended_at: new Date().toISOString(),
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone, notes: draft.notes.trim() || null,
      entries: draft.entries.flatMap((e, k) => (!isCounted(e) ? [] : [{
        exercise_id: e.exercise_id, effort: e.effort,
        // A link is kept only if the exercise below it is saved too.
        superset_next: !!e.superset_next && !!draft.entries[k + 1] && isCounted(draft.entries[k + 1]),
        sets: loggedSets(e).flatMap(s => [
          { reps: s.reps, weight_kg: kg(s.weight), warmup: !!s.warmup },
          ...(s.warmup ? [] : (s.drops ?? []).filter(x => x.reps !== null && x.reps > 0)
            .map(x => ({ reps: x.reps, weight_kg: kg(x.weight), drop: true }))),
        ]),
        distance_m: e.kind === 'cardio' && e.distance ? round(toM(e.distance, units.distance), 1) : null,
        duration_s: e.kind !== 'strength' && e.minutes ? Math.round(e.minutes * 60) : null,
        incline_pct: e.treadmill && e.incline !== null && e.incline !== undefined ? e.incline : null,
      }])),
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

  // Finishing a superset's last exercise closes the whole superset.
  const finishExercise = (key: string) => {
    setDraft(d => {
      const i = d.entries.findIndex(x => x.key === key);
      const from = supersetStart(d.entries, i);
      return { ...d, entries: d.entries.map((x, j) => (j >= from && j <= i ? { ...x, open: false } : x)) };
    });
    setPickerSearch('');
    if (draft.rest_until) skipRest();
  };

  const onDragStart = (ev: DragStartEvent) => { setDragging(String(ev.active.id)); navigator.vibrate?.(15); };
  const onDragEnd = (ev: DragEndEvent) => {
    setDragging(null);
    dragEnded.current = Date.now();
    const over = ev.over;
    if (!over || ev.active.id === over.id) return;
    setDraft(d => {
      const from = d.entries.findIndex(x => x.key === ev.active.id);
      const to = d.entries.findIndex(x => x.key === over.id);
      return from < 0 || to < 0 ? d : { ...d, entries: moveTo(d.entries, from, to) };
    });
  };

  const discard = () => { localStorage.removeItem(DRAFT); if (draft.rest_until) restOnHub(null); onClose(); };
  const head = analysisHeadline(result);
  const dragged = draft.entries.find(e => e.key === dragging);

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

      {draft.entries.length > 1 && (
        <p className="text-[11px] text-neutral-500 px-1">Hold an exercise’s name to move it. Link two exercises to make a superset.</p>
      )}

      <DndContext sensors={sensors} collisionDetection={closestCenter} modifiers={[verticalOnly]}
        onDragStart={onDragStart} onDragEnd={onDragEnd} onDragCancel={() => { setDragging(null); dragEnded.current = Date.now(); }}>
        <SortableContext items={draft.entries.map(e => e.key)} strategy={verticalListSortingStrategy}>
          <div className="flex flex-col">
            {draft.entries.map((e, i) => (
              <div key={e.key}>
                <Sortable id={e.key}>
                  {handle => (
                    <EntryCard e={e} handle={handle} update={f => update(e.key, f)} toggleDone={j => toggleDone(e, j)}
                      inSuperset={!!e.superset_next || !!draft.entries[i - 1]?.superset_next}
                      onToggleOpen={() => { if (Date.now() - dragEnded.current > 250) update(e.key, x => ({ ...x, open: !x.open })); }}
                      finishExercise={e.superset_next ? null : () => finishExercise(e.key)}
                      remove={() => setDraft(d => ({ ...d, entries: removeAt(d.entries, d.entries.findIndex(x => x.key === e.key)) }))} />
                  )}
                </Sortable>
                {i < draft.entries.length - 1 && (
                  <SupersetLink linked={!!e.superset_next} hidden={!!dragging} names={[e.name, draft.entries[i + 1].name]}
                    onToggle={() => update(e.key, x => ({ ...x, superset_next: !x.superset_next }))} />
                )}
              </div>
            ))}
          </div>
        </SortableContext>
        <DragOverlay>
          {dragged ? (
            <div className={`${card} shadow-2xl ring-1 ring-blue-500/50 text-sm font-medium text-neutral-100`}>{dragged.name}</div>
          ) : null}
        </DragOverlay>
      </DndContext>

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

/** What a card spreads on the part you hold to drag it. */
type Handle = { listeners?: object; attributes: object };

function Sortable({ id, children }: { id: string; children: (h: Handle) => ReactNode }) {
  const { setNodeRef, transform, transition, isDragging, listeners, attributes } = useSortable({ id });
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition, opacity: isDragging ? 0.35 : undefined };
  return <div ref={setNodeRef} style={style}>{children({ listeners, attributes })}</div>;
}

/** The gap between two exercises: tap to make (or undo) a superset; linked ones are joined by a line. */
function SupersetLink({ linked, hidden, names, onToggle }: { linked: boolean; hidden: boolean; names: [string, string]; onToggle: () => void }) {
  return (
    <div className={`relative h-9 flex items-center justify-center ${hidden ? 'invisible' : ''}`}>
      {linked && <span aria-hidden className="absolute left-6 -top-1 -bottom-1 w-1 rounded-full bg-violet-500/70" />}
      <button type="button" onClick={onToggle} aria-pressed={linked}
        aria-label={linked ? `Undo the superset of ${names[0]} and ${names[1]}` : `Superset ${names[0]} with ${names[1]}`}
        className={`min-h-8 px-3 rounded-full text-[11px] inline-flex items-center gap-1.5 ${linked
          ? 'bg-violet-500/15 text-violet-200 hover:bg-violet-500/25' : 'text-neutral-600 hover:text-neutral-300 hover:bg-neutral-900'}`}>
        <Link2 size={13} /> {linked ? 'Superset' : 'Link as superset'}
      </button>
    </div>
  );
}

function EntryCard({ e, handle, update, remove, toggleDone, onToggleOpen, finishExercise, inSuperset }: {
  e: DraftEntry; handle: Handle; update: (f: (e: DraftEntry) => DraftEntry) => void; remove: () => void;
  toggleDone: (i: number) => void; onToggleOpen: () => void;
  /** null: this exercise leads into the next one of a superset, which has the button. */
  finishExercise: (() => void) | null; inSuperset: boolean;
}) {
  const units = useUnits();
  const setAction = 'min-h-9 px-2.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs text-neutral-200 flex items-center gap-1';
  const numIn = 'w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-2 text-sm text-center text-neutral-100 placeholder:text-neutral-600 focus:outline-none focus:border-neutral-600';
  // Last session's numbers show greyed in the empty boxes.
  const lastMin = e.last?.duration_s ? String(round(e.last.duration_s / 60, 1)) : undefined;
  const lastDist = e.last?.distance_m ? String(round(mTo(e.last.distance_m, units.distance), 2)) : undefined;
  const done = e.sets.filter(s => s.reps && !s.warmup).length;
  // Working sets are numbered 1, 2, 3…; warm-ups show W and don't take a number.
  const setLabel = (i: number) => (e.sets[i].warmup ? 'W' : String(e.sets.slice(0, i + 1).filter(s => !s.warmup).length));
  const setSet = (i: number, p: Partial<DraftSet>) => update(x => ({ ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, ...p } : y)) }));
  const setDrop = (i: number, k: number, p: { weight?: number | null; reps?: number | null }) =>
    update(x => ({ ...x, sets: x.sets.map((y, j) => (j === i ? { ...y, drops: (y.drops ?? []).map((d, m) => (m === k ? { ...d, ...p } : d)) } : y)) }));
  // Tapping a set's number opens its actions (warm-up, drop set, remove) under it.
  const [menu, setMenu] = useState<number | null>(null);
  const act = (f: () => void) => { f(); setMenu(null); };
  return (
    <section className={`${card} ${inSuperset ? 'border-violet-500/40' : ''}`}>
      <div className="flex items-center gap-2">
        <button type="button" onClick={onToggleOpen} aria-expanded={e.open} {...handle.attributes} {...handle.listeners}
          aria-roledescription="exercise; hold to move"
          className="flex-1 min-w-0 text-left flex items-center gap-2 select-none touch-manipulation [-webkit-touch-callout:none]">
          <span className="text-sm font-medium text-neutral-100 truncate">{e.name}</span>
          {!e.open && <span className="text-xs text-neutral-500 shrink-0">{e.kind === 'cardio' ? (e.distance ? `${e.distance} ${units.distance}` : '') : e.kind === 'sport' ? (e.minutes ? `${e.minutes} min` : '') : `${done} set${done === 1 ? '' : 's'}`}</span>}
          {e.open ? <ChevronUp size={16} className="text-neutral-500 shrink-0" /> : <ChevronDown size={16} className="text-neutral-500 shrink-0" />}
        </button>
        <button type="button" onClick={remove} aria-label={`Remove ${e.name}`} className="size-9 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><Trash2 size={15} /></button>
      </div>
      {e.open && (
        <div className="mt-3 space-y-3">
          {e.kind === 'sport' ? (
            <label className="block">
              <span className="block text-xs text-neutral-500 mb-1">Time (minutes)</span>
              <NumberField value={e.minutes} onChange={v => update(x => ({ ...x, minutes: v }))} min={0} max={1440} className={numIn} ariaLabel="Minutes" placeholder={lastMin} />
            </label>
          ) : e.kind === 'cardio' ? (
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="block text-xs text-neutral-500 mb-1">Distance ({units.distance})</span>
                <NumberField value={e.distance} onChange={v => update(x => ({ ...x, distance: v }))} min={0} max={1000} className={numIn} ariaLabel="Distance" placeholder={lastDist} />
              </label>
              <label className="block">
                <span className="block text-xs text-neutral-500 mb-1">Time (minutes)</span>
                <NumberField value={e.minutes} onChange={v => update(x => ({ ...x, minutes: v }))} min={0} max={1440} className={numIn} ariaLabel="Minutes" placeholder={lastMin} />
              </label>
              {e.treadmill && (
                <label className="block col-span-2">
                  <span className="block text-xs text-neutral-500 mb-1">Incline (%) · 1% is like running outside</span>
                  <NumberField value={e.incline ?? null} onChange={v => update(x => ({ ...x, incline: v }))} min={0} max={40} className={numIn}
                    ariaLabel="Incline percent" placeholder={e.last?.incline_pct != null ? String(e.last.incline_pct) : undefined} />
                </label>
              )}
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
                  <div key={i} className="space-y-1.5">
                    <div className="grid grid-cols-[2rem_1fr_1fr_2.75rem] gap-2 items-center">
                      <button type="button" aria-expanded={menu === i}
                        aria-label={`${s.warmup ? 'Warm-up set' : `Set ${setLabel(i)}`}: options`}
                        onClick={() => setMenu(menu === i ? null : i)}
                        className={`h-11 rounded-lg text-xs tabular-nums ${s.warmup ? 'bg-amber-500/20 text-amber-300 font-semibold' : menu === i ? 'bg-neutral-800 text-neutral-200' : 'text-neutral-500 hover:bg-neutral-800 hover:text-neutral-300'}`}>
                        {setLabel(i)}
                      </button>
                      <NumberField value={s.weight} min={0} max={2000} className={numIn} ariaLabel={`Set ${i + 1} weight`}
                        placeholder={weightHint(lastSet(e, i), units)} onChange={v => setSet(i, { weight: v })} />
                      <NumberField value={s.reps} min={0} max={1000} integer className={numIn} ariaLabel={`Set ${i + 1} reps`}
                        placeholder={lastSet(e, i)?.reps?.toString()} onChange={v => setSet(i, { reps: v })} />
                      <button type="button" aria-label={s.done ? `Set ${i + 1} done` : `Mark set ${i + 1} done`} aria-pressed={s.done}
                        onClick={() => toggleDone(i)}
                        className={`size-11 rounded-lg flex items-center justify-center ${s.done ? 'bg-emerald-500 text-neutral-950' : 'bg-neutral-800 text-neutral-500 hover:bg-neutral-700'}`}>
                        <Check size={18} strokeWidth={3} />
                      </button>
                    </div>
                    {menu === i && (
                      <div className="ml-10 flex flex-wrap gap-1.5">
                        <button type="button" className={setAction}
                          onClick={() => act(() => setSet(i, s.warmup ? { warmup: false } : { warmup: true, drops: undefined }))}>
                          {s.warmup ? 'Make it a working set' : 'Warm-up'}
                        </button>
                        {!s.warmup && (
                          <button type="button" className={setAction}
                            onClick={() => act(() => setSet(i, { drops: [...(s.drops ?? []), { weight: null, reps: null }] }))}>
                            <Plus size={12} /> Drop set
                          </button>
                        )}
                        {e.sets.length > 1 && (
                          <button type="button" className={`${setAction} hover:text-red-300`}
                            onClick={() => act(() => update(x => ({ ...x, sets: x.sets.filter((_, j) => j !== i) })))}>
                            <Trash2 size={12} /> Remove set
                          </button>
                        )}
                      </div>
                    )}
                    {(s.drops ?? []).map((d, k) => (
                      <div key={k} className="grid grid-cols-[2rem_1fr_1fr_2.75rem] gap-2 items-center">
                        <span className="text-center text-xs text-violet-300" aria-hidden>↓</span>
                        <NumberField value={d.weight} min={0} max={2000} className={numIn} ariaLabel={`Set ${i + 1} drop ${k + 1} weight`}
                          placeholder={weightHint(lastDrop(e, i, k), units)} onChange={v => setDrop(i, k, { weight: v })} />
                        <NumberField value={d.reps} min={0} max={1000} integer className={numIn} ariaLabel={`Set ${i + 1} drop ${k + 1} reps`}
                          placeholder={lastDrop(e, i, k)?.reps?.toString()} onChange={v => setDrop(i, k, { reps: v })} />
                        <button type="button" aria-label={`Remove drop ${k + 1} of set ${i + 1}`}
                          onClick={() => setSet(i, { drops: (s.drops ?? []).filter((_, m) => m !== k) })}
                          className="size-11 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><X size={14} /></button>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
              <div className="mt-2 flex gap-2">
                <button type="button" className="flex-1 min-h-10 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs text-neutral-200 flex items-center justify-center gap-1"
                  onClick={() => update(x => {
                    const prev = x.sets[x.sets.length - 1];
                    return { ...x, sets: [...x.sets, { weight: prev?.weight ?? null, reps: prev?.reps ?? null, done: false, warmup: false }] };
                  })}>
                  <Plus size={14} /> Add set
                </button>
                {e.sets.length > 1 && (
                  <button type="button" className="min-h-10 px-3 rounded-lg text-xs text-neutral-500 hover:text-neutral-300 hover:bg-neutral-800"
                    onClick={() => update(x => ({ ...x, sets: x.sets.slice(0, -1) }))}>Remove last</button>
                )}
              </div>
              <p className="mt-1.5 text-[11px] text-neutral-500">
                Tap a set’s number to make it a warm-up (W: logged, but not counted towards records or muscles),
                add a drop set (a lighter part ↓, ticked with it; together they count as one set) or remove it.
              </p>
            </div>
          )}
          <div>
            <span className="block text-xs text-neutral-500 mb-1">
              {e.kind === 'sport' ? 'Effort' : 'RPE'} (1 easy – 10 all-out)
              {e.last?.effort ? <span className="text-neutral-400"> · last time <span className="font-semibold text-neutral-200 tabular-nums">{e.last.effort}</span></span> : null}
            </span>
            <div className="grid grid-cols-10 gap-1" role="radiogroup" aria-label="RPE">
              {Array.from({ length: 10 }, (_, i) => i + 1).map(n => (
                <button key={n} type="button" role="radio" aria-checked={e.effort === n}
                  onClick={() => update(x => ({ ...x, effort: x.effort === n ? null : n }))}
                  className={`min-h-9 rounded-md text-xs tabular-nums ${e.effort === n ? 'bg-blue-600 text-white' : 'bg-neutral-950 border border-neutral-800 text-neutral-400 hover:bg-neutral-800'}`}>
                  {n}
                </button>
              ))}
            </div>
            {e.kind !== 'strength' && <p className="mt-1.5 text-[11px] text-neutral-400">{effortHint(e.effort)}</p>}
          </div>
          {finishExercise ? (
            <button type="button" onClick={finishExercise}
              className="w-full min-h-10 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-200 flex items-center justify-center gap-1.5">
              <Check size={14} strokeWidth={3} /> {inSuperset ? 'Finish superset' : 'Finish exercise'}
            </button>
          ) : (
            <p className="text-[11px] text-violet-300/80">Superset: go straight to the next exercise. The rest timer starts after its set.</p>
          )}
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
