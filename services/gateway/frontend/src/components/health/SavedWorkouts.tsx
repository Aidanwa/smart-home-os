import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { ArrowDown, ArrowUp, Bookmark, Link2, Pencil, Play, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { NumberField } from '../routines/NumberField';
import {
  card, dayLabel, fieldInput, getJSON, primaryBtn, quietBtn, sectionTitle, send,
  type Exercise, type Workout, type WorkoutTemplate,
} from './api';
import { ExercisePicker } from './WorkoutLogger';
import { draftFromTemplate, draftFromWorkout, moveTo, removeAt, type Draft } from './workoutDraft';

const TEMPLATES = '/api/health/templates';

async function loadTemplates() {
  return (await getJSON<{ templates: WorkoutTemplate[] }>(TEMPLATES, 'load your saved workouts'))?.templates ?? null;
}

/** Replace the list on the hub; the saved list, or null after a toast. */
async function putTemplates(templates: WorkoutTemplate[], what: string) {
  return (await send<{ templates: WorkoutTemplate[] }>('PUT', TEMPLATES, { templates }, what))?.templates ?? null;
}

/** Saved workouts and every exercise (hidden ones too, so a saved workout's names resolve). */
function useSaved(active: boolean) {
  const [templates, setTemplates] = useState<WorkoutTemplate[] | null>(null);
  const [exercises, setExercises] = useState<Exercise[]>([]);
  const reload = useCallback(async () => {
    const [t, ex] = await Promise.all([loadTemplates(), getJSON<Exercise[]>('/api/health/exercises?include_hidden=true', 'load your exercises')]);
    if (t) setTemplates(t);
    if (ex) setExercises(ex);
  }, []);
  useEffect(() => {
    if (!active) return;
    let alive = true;
    (async () => { if (alive) await reload(); })();
    return () => { alive = false; };
  }, [active, reload]);
  return { templates, setTemplates, exercises, reload };
}

const names = (t: WorkoutTemplate, exercises: Exercise[]) =>
  t.exercises.map(x => exercises.find(e => e.id === x.exercise_id)?.name).filter(Boolean).join(' · ');

/** The logger's empty state: start from a saved workout or repeat a recent one. */
export function StartFrom({ onStart }: { onStart: (d: Draft) => void }) {
  const { templates, exercises } = useSaved(true);
  const [recent, setRecent] = useState<Workout[] | null>(null);
  useEffect(() => {
    let alive = true;
    (async () => {
      const ws = await getJSON<Workout[]>('/api/health/workouts?days=60', 'load recent workouts');
      if (alive && ws) setRecent(ws.slice(0, 5));
    })();
    return () => { alive = false; };
  }, []);
  if (!templates?.length && !recent?.length) return null;
  return (
    <div className="grid gap-3 md:grid-cols-2 items-start">
      {!!templates?.length && (
        <section className={card}>
          <h2 className={sectionTitle}>Start from a saved workout</h2>
          <ul className="mt-2 -mx-2">
            {templates.map(t => (
              <li key={t.id}>
                <button type="button" onClick={() => onStart(draftFromTemplate(t, exercises))}
                  className="w-full text-left px-2 py-2.5 rounded-lg hover:bg-neutral-800/60 flex items-center gap-3">
                  <Bookmark size={16} className="text-blue-300 shrink-0" />
                  <span className="min-w-0">
                    <span className="block text-sm text-neutral-100 truncate">{t.name}</span>
                    <span className="block text-xs text-neutral-500 truncate">{names(t, exercises)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!recent?.length && (
        <section className={card}>
          <h2 className={sectionTitle}>Repeat a recent workout</h2>
          <p className="text-xs text-neutral-500 mt-1">Loads its exercises and numbers; change anything before you tick a set.</p>
          <ul className="mt-2 -mx-2">
            {recent.map(w => (
              <li key={w.id}>
                <button type="button" onClick={() => onStart(draftFromWorkout(w))}
                  className="w-full text-left px-2 py-2.5 rounded-lg hover:bg-neutral-800/60 flex items-center gap-3">
                  <RotateCcw size={16} className="text-neutral-400 shrink-0" />
                  <span className="min-w-0">
                    <span className="block text-sm text-neutral-100">{dayLabel(w.date, 'long')}</span>
                    <span className="block text-xs text-neutral-500 truncate">{w.entries.map(e => e.exercise).join(' · ')}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** Ask for a name and add these exercises as a saved workout. */
export function SaveAsDialog({ open, onOpenChange, exercises }: {
  open: boolean; onOpenChange: (o: boolean) => void; exercises: WorkoutTemplate['exercises'];
}) {
  const [name, setName] = useState('');
  const save = async () => {
    const current = await loadTemplates();
    if (!current) return;
    const n = name.trim();
    const same = current.find(t => t.name.toLowerCase() === n.toLowerCase());
    const next = same ? current.map(t => (t === same ? { ...t, exercises } : t)) : [...current, { id: '', name: n, exercises }];
    if (await putTemplates(next, 'save the workout')) {
      toast.success(same ? `${n} updated` : `Saved as ${n}`);
      setName('');
      onOpenChange(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) setName(''); onOpenChange(o); }}>
      <DialogContent className="max-w-sm">
        <DialogTitle>Save as a workout</DialogTitle>
        <DialogDescription>Keeps the exercises and how many sets, not the weights. Using a saved name replaces that one.</DialogDescription>
        <input className={`${fieldInput} mt-4`} placeholder="e.g. Push day" maxLength={40} value={name} autoFocus
          onChange={e => setName(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && name.trim()) void save(); }} />
        <div className="mt-4 flex gap-2">
          <button type="button" className={`${quietBtn} flex-1`} onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="button" className={`${primaryBtn} flex-1`} disabled={!name.trim()} onClick={save}>Save</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Settings-style list of saved workouts: start, edit, delete, add. */
export function SavedWorkoutsDialog({ open, onOpenChange, onStart }: {
  open: boolean; onOpenChange: (o: boolean) => void; onStart: (d: Draft) => void;
}) {
  const { templates, setTemplates, exercises, reload } = useSaved(open);
  const [editing, setEditing] = useState<WorkoutTemplate | null>(null);
  const [deleting, setDeleting] = useState<WorkoutTemplate | null>(null);

  const saveOne = async (t: WorkoutTemplate) => {
    const list = templates ?? [];
    const next = t.id && list.some(x => x.id === t.id) ? list.map(x => (x.id === t.id ? t : x)) : [...list, t];
    const res = await putTemplates(next, 'save the workout');
    if (res) { setTemplates(res); setEditing(null); }
  };
  const remove = async () => {
    if (!deleting) return false;
    const res = await putTemplates((templates ?? []).filter(t => t.id !== deleting.id), 'delete the saved workout');
    if (!res) return false;
    setTemplates(res);
    return true;
  };

  return (
    <Dialog open={open} onOpenChange={o => { if (!o) setEditing(null); onOpenChange(o); }}>
      <DialogContent className="max-w-lg">
        <DialogTitle>{editing ? (editing.id ? `Edit ${editing.name}` : 'New saved workout') : 'Saved workouts'}</DialogTitle>
        <DialogDescription>{editing ? 'Exercises and how many sets to start with. The logger shows last time’s weights.' : 'Start one, or set up your splits.'}</DialogDescription>
        {editing ? (
          <TemplateEditor key={editing.id || 'new'} initial={editing} exercises={exercises} onCancel={() => setEditing(null)} onSave={saveOne} onExercisesChanged={reload} />
        ) : (
          <>
            <ul className="mt-4 max-h-[55dvh] overflow-y-auto -mx-1 px-1 space-y-2">
              {templates === null && <li className="text-sm text-neutral-500">Loading…</li>}
              {templates?.length === 0 && <li className="text-sm text-neutral-500">None yet. Add one, or save a workout from the logger.</li>}
              {templates?.map(t => (
                <li key={t.id} className="rounded-xl border border-neutral-800 p-3 flex items-center gap-2">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-neutral-100 truncate">{t.name}</p>
                    <p className="text-xs text-neutral-500 truncate">{names(t, exercises) || 'No exercises'}</p>
                  </div>
                  <button type="button" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}
                    className="size-9 rounded-lg text-neutral-400 hover:text-neutral-100 hover:bg-neutral-800 flex items-center justify-center"><Pencil size={15} /></button>
                  <button type="button" aria-label={`Delete ${t.name}`} onClick={() => setDeleting(t)}
                    className="size-9 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><Trash2 size={15} /></button>
                  <button type="button" aria-label={`Start ${t.name}`} onClick={() => { onOpenChange(false); onStart(draftFromTemplate(t, exercises)); }}
                    className="size-9 rounded-lg bg-blue-600 hover:bg-blue-500 text-white flex items-center justify-center"><Play size={15} /></button>
                </li>
              ))}
            </ul>
            <div className="mt-4 flex gap-2">
              <button type="button" className={`${quietBtn} flex-1`} onClick={() => onOpenChange(false)}>Done</button>
              <button type="button" className={`${primaryBtn} flex-1 flex items-center justify-center gap-1.5`}
                onClick={() => setEditing({ id: '', name: '', exercises: [] })}><Plus size={15} /> New</button>
            </div>
          </>
        )}
        <ConfirmDialog open={!!deleting} onOpenChange={o => !o && setDeleting(null)} title={`Delete ${deleting?.name ?? ''}?`}
          description="Only the saved workout goes; workouts you logged with it stay." confirmLabel="Delete" destructive onConfirm={remove} />
      </DialogContent>
    </Dialog>
  );
}

function TemplateEditor({ initial, exercises, onSave, onCancel, onExercisesChanged }: {
  initial: WorkoutTemplate; exercises: Exercise[]; onSave: (t: WorkoutTemplate) => void; onCancel: () => void;
  onExercisesChanged: () => void;
}) {
  const [name, setName] = useState(initial.name);
  const [items, setItems] = useState(initial.exercises);
  const [picking, setPicking] = useState(false);
  const [known, setKnown] = useState(exercises);
  const byId = new Map(known.map(e => [e.id, e]));
  const move = (i: number, d: number) => setItems(xs => moveTo(xs, i, i + d));
  return (
    <div className="mt-4 space-y-3">
      <input className={fieldInput} placeholder="Name, e.g. Push day" maxLength={40} value={name} onChange={e => setName(e.target.value)} />
      <ul className="max-h-[45dvh] overflow-y-auto space-y-1.5 -mx-1 px-1">
        {items.map((x, i) => {
          const ex = byId.get(x.exercise_id);
          return (
            <li key={`${x.exercise_id}-${i}`} className={`grid grid-cols-[1fr_4.5rem_auto] gap-2 items-center ${x.superset_next || items[i - 1]?.superset_next ? 'border-l-2 border-violet-500/60 pl-2' : ''}`}>
              <span className="text-sm text-neutral-200 truncate">{ex?.name ?? 'Removed exercise'}</span>
              {ex?.kind === 'cardio' ? <span className="text-xs text-neutral-500 text-center">cardio</span> : (
                <label className="flex items-center gap-1">
                  <NumberField value={x.sets} min={1} max={20} integer ariaLabel={`Sets of ${ex?.name ?? 'exercise'}`}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-1.5 text-sm text-center text-neutral-100 focus:outline-none focus:border-neutral-600"
                    onChange={v => setItems(xs => xs.map((y, j) => (j === i ? { ...y, sets: v } : y)))} />
                  <span className="text-[11px] text-neutral-500">sets</span>
                </label>
              )}
              <span className="flex">
                <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}
                  className="size-8 rounded-lg text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800 disabled:opacity-30 flex items-center justify-center"><ArrowUp size={14} /></button>
                <button type="button" aria-label="Move down" disabled={i === items.length - 1} onClick={() => move(i, 1)}
                  className="size-8 rounded-lg text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800 disabled:opacity-30 flex items-center justify-center"><ArrowDown size={14} /></button>
                <button type="button" aria-label={x.superset_next ? 'Unlink from the next exercise' : 'Superset with the next exercise'} aria-pressed={!!x.superset_next}
                  disabled={i === items.length - 1} onClick={() => setItems(xs => xs.map((y, j) => (j === i ? { ...y, superset_next: !y.superset_next } : y)))}
                  className={`size-8 rounded-lg hover:bg-neutral-800 disabled:opacity-30 flex items-center justify-center ${x.superset_next ? 'text-violet-300' : 'text-neutral-500 hover:text-neutral-200'}`}>
                  <Link2 size={14} /></button>
                <button type="button" aria-label={`Remove ${ex?.name ?? 'exercise'}`} onClick={() => setItems(xs => removeAt(xs, i))}
                  className="size-8 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><Trash2 size={14} /></button>
              </span>
            </li>
          );
        })}
      </ul>
      <button type="button" onClick={() => setPicking(true)}
        className="w-full min-h-11 rounded-xl border border-dashed border-neutral-700 text-sm text-neutral-300 hover:bg-neutral-900/60 flex items-center justify-center gap-2">
        <Plus size={16} /> Add exercise
      </button>
      <div className="flex gap-2 pt-1">
        <button type="button" className={`${quietBtn} flex-1`} onClick={onCancel}>Cancel</button>
        <button type="button" className={`${primaryBtn} flex-1`} disabled={!name.trim() || items.length === 0}
          onClick={() => onSave({ id: initial.id, name: name.trim(), exercises: items })}>Save</button>
      </div>
      <ExercisePicker open={picking} onOpenChange={setPicking} onPick={ex => {
        setPicking(false);
        if (!byId.has(ex.id)) { setKnown(k => [...k, ex]); onExercisesChanged(); }
        setItems(xs => [...xs, { exercise_id: ex.id, sets: ex.kind === 'cardio' ? 0 : 3 }]);
      }} />
    </div>
  );
}
