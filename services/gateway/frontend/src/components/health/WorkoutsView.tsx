import { useCallback, useEffect, useState } from 'react';
import { Activity, Bookmark, Dumbbell, HeartPulse, Eye, EyeOff, ListChecks, Play, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { fmtDistance, fmtDuration, fmtPace, kgTo, round, useUnits } from '../../lib/units';
import {
  addDays, card, CATEGORY_TEXT, dayLabel, fmtMinutes, getJSON, HEALTH_CHANGED, healthChanged, primaryBtn, quietBtn, sectionTitle, send,
  type Exercise, type Workout, type WorkoutAnalysis,
} from './api';
import { WorkoutAnalysisView } from './WorkoutAnalysis';
import { MusclePicker } from './MusclePicker';
import { muscleIndex, useMuscleTree } from './muscles';
import { ActivityLogDialog } from './ActivityLog';
import { SaveAsDialog, SavedWorkoutsDialog } from './SavedWorkouts';
import { draftFromWorkout, groupSets, startDraft, templateExercises, type Draft } from './workoutDraft';

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  const day = (new Date(y, m - 1, d).getDay() + 6) % 7;
  return addDays(iso, -day);
}

export function WorkoutsView({ today, go, hasDraft }: { today: string; go: (p: string) => void; hasDraft: boolean }) {
  const units = useUnits();
  const [list, setList] = useState<Workout[] | null>(null);
  const [open, setOpen] = useState<Workout | null>(null);
  const [exercises, setExercises] = useState(false);
  const [saved, setSaved] = useState(false);
  const [activity, setActivity] = useState(false);
  const [replacing, setReplacing] = useState<Draft | null>(null);
  // Starting from a saved or past workout; asks first if one is in progress.
  const start = (d: Draft) => { if (hasDraft) setReplacing(d); else startDraft(d, go); };

  const load = useCallback(async () => {
    const ws = await getJSON<Workout[]>('/api/health/workouts?days=120', 'load your workouts');
    if (ws) setList(ws);
  }, []);
  useEffect(() => {
    let alive = true;
    const run = () => { if (alive) void load(); };
    run();
    window.addEventListener(HEALTH_CHANGED, run);
    return () => { alive = false; window.removeEventListener(HEALTH_CHANGED, run); };
  }, [load]);

  const weeks = new Map<string, Workout[]>();
  for (const w of list ?? []) {
    const k = mondayOf(w.date);
    weeks.set(k, [...(weeks.get(k) ?? []), w]);
  }
  const thisMonday = mondayOf(today);

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <button type="button" className={`${primaryBtn} flex-1 flex items-center justify-center gap-2`} onClick={() => go('workouts/new')}>
          {hasDraft ? <><Play size={16} /> Resume workout</> : <><Plus size={16} /> Start workout</>}
        </button>
        <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => setActivity(true)} aria-label="Log activity">
          <Activity size={16} /> <span className="hidden sm:inline">Log activity</span>
        </button>
        <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => go('workouts/test')} aria-label="Fitness test">
          <HeartPulse size={16} /> <span className="hidden sm:inline">Fitness test</span>
        </button>
        <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => setSaved(true)}>
          <Bookmark size={16} /> <span className="hidden sm:inline">Saved</span>
        </button>
        <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => setExercises(true)}>
          <ListChecks size={16} /> <span className="hidden sm:inline">Exercises</span>
        </button>
      </div>

      {list === null ? <div className="h-32 rounded-2xl bg-neutral-900/60 animate-pulse" /> : list.length === 0 ? (
        <div className={`${card} text-center py-10`}>
          <Dumbbell size={28} className="mx-auto text-neutral-600" />
          <p className="mt-3 text-sm text-neutral-400">No workouts yet. Start one at the gym, or log a sport or activity you did.</p>
        </div>
      ) : [...weeks.entries()].map(([monday, ws]) => {
        const elapsedDays = monday === thisMonday ? Math.min(7, (Date.parse(today) - Date.parse(monday)) / 86_400_000 + 1) : 7;
        const trained = new Set(ws.map(w => w.date)).size;
        const cats = [...new Set(ws.flatMap(w => w.entries.map(e => e.category)).filter(Boolean))] as string[];
        return (
          <section key={monday}>
            <div className="flex items-baseline justify-between gap-2 px-1 mb-2">
              <h2 className={sectionTitle}>{monday === thisMonday ? 'This week' : `Week of ${dayLabel(monday, 'long').replace(/^\w+, /, '')}`}</h2>
              <span className="text-xs text-neutral-500">
                {ws.length} workout{ws.length === 1 ? '' : 's'} · {Math.max(0, Math.round(elapsedDays) - trained)} rest day{Math.round(elapsedDays) - trained === 1 ? '' : 's'}
                {cats.length ? ` · ${cats.map(c => CATEGORY_TEXT[c] ?? c).join(', ')}` : ''}
              </span>
            </div>
            <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
              {ws.map(w => {
                const sets = w.entries.reduce((a, e) => a + e.sets.filter(s => !s.warmup && !s.drop).length, 0);
                const mins = w.ended_at ? Math.round((Date.parse(w.ended_at) - Date.parse(w.started_at)) / 60000) : null;
                return (
                  <li key={w.id}>
                    <button type="button" onClick={() => setOpen(w)} className={`${card} w-full text-left hover:bg-neutral-900/70`}>
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="text-sm font-medium text-neutral-100">{w.date === today ? 'Today' : dayLabel(w.date, 'long')}</span>
                        <span className="text-xs text-neutral-500">{sets ? `${sets} sets` : ''}{mins ? ` · ${mins} min` : ''}</span>
                      </div>
                      <p className="mt-1 text-xs text-neutral-400 line-clamp-2">{w.entries.map(e => e.exercise).join(' · ')}</p>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}

      <WorkoutDialog workout={open} onClose={() => setOpen(null)} units={units}
        onAgain={w => { setOpen(null); start(draftFromWorkout(w)); }} />
      <ExercisesDialog open={exercises} onOpenChange={setExercises} />
      <ActivityLogDialog open={activity} onOpenChange={setActivity} />
      <SavedWorkoutsDialog open={saved} onOpenChange={setSaved} onStart={start} />
      <ConfirmDialog open={!!replacing} onOpenChange={o => !o && setReplacing(null)} title="Replace the workout in progress?"
        description="The one you’re logging now is discarded." confirmLabel="Replace" destructive
        onConfirm={() => { if (replacing) startDraft(replacing, go); }} />
    </div>
  );
}

function WorkoutDialog({ workout, onClose, units, onAgain }: {
  workout: Workout | null; onClose: () => void; units: ReturnType<typeof useUnits>; onAgain: (w: Workout) => void;
}) {
  const [analysis, setAnalysis] = useState<WorkoutAnalysis | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [saveAs, setSaveAs] = useState(false);
  const showAnalysis = async () => {
    if (workout) setAnalysis(await getJSON<WorkoutAnalysis>(`/api/health/workouts/${workout.id}/analysis`, 'compare the workout'));
  };
  const del = async () => {
    if (!workout) return false;
    const ok = await send('DELETE', `/api/health/workouts/${workout.id}`, undefined, 'delete the workout');
    if (!ok) return false;
    healthChanged();
    onClose();
    return true;
  };
  return (
    <Dialog open={!!workout} onOpenChange={o => { if (!o) { setAnalysis(null); onClose(); } }}>
      <DialogContent className="max-w-lg">
        {workout && (
          <>
            <DialogTitle>{dayLabel(workout.date, 'long')}</DialogTitle>
            <DialogDescription>
              {new Date(workout.started_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}
              {workout.ended_at ? ` · ${fmtDuration(Math.round((Date.parse(workout.ended_at) - Date.parse(workout.started_at)) / 1000))}` : ''}
            </DialogDescription>
            {analysis ? <WorkoutAnalysisView a={analysis} /> : (
              <ul className="mt-4 space-y-3">
                {workout.entries.map((e, i) => (
                  <li key={e.id} className={e.superset_next || workout.entries[i - 1]?.superset_next ? 'border-l-2 border-violet-500/60 pl-2.5' : ''}>
                    <p className="text-sm font-medium text-neutral-100">{e.exercise}{e.effort ? <span className="text-xs text-neutral-500 font-normal"> · {e.kind === 'sport' ? 'effort' : 'RPE'} {e.effort}</span> : null}
                      {e.superset_next && <span className="text-xs text-violet-300 font-normal"> · superset with next</span>}</p>
                    <p className="text-xs text-neutral-400 mt-0.5">
                      {e.kind === 'sport' ? fmtMinutes(e.duration_s) : e.kind === 'cardio'
                        ? `${fmtDistance(e.distance_m, units.distance)} · ${fmtDuration(e.duration_s)} · ${fmtPace(e.pace_s_per_km, units.distance)}${e.incline_pct ? ` · ${e.incline_pct}% incline` : ''}`
                        : groupSets(e.sets).map(g => [g.set, ...g.drops].map((s, j) => `${j ? '↓' : s.warmup ? 'W ' : ''}${s.weight_kg ? round(kgTo(s.weight_kg, units.weight), 1) : 'BW'}×${s.reps ?? 0}`).join(' ')).join(', ')}
                    </p>
                  </li>
                ))}
                {workout.notes && <li className="text-xs text-neutral-400 italic">{workout.notes}</li>}
              </ul>
            )}
            <div className="mt-5 flex flex-wrap gap-x-4 gap-y-2">
              <button type="button" onClick={() => onAgain(workout)} className="text-sm text-blue-300 hover:text-blue-200 inline-flex items-center gap-1.5 min-h-9">
                <RotateCcw size={14} /> Do again
              </button>
              <button type="button" onClick={() => setSaveAs(true)} className="text-sm text-blue-300 hover:text-blue-200 inline-flex items-center gap-1.5 min-h-9">
                <Bookmark size={14} /> Save as a workout
              </button>
            </div>
            <div className="mt-3 flex gap-2">
              <button type="button" onClick={() => setConfirm(true)} aria-label="Delete workout"
                className="min-h-11 px-3 rounded-xl text-neutral-400 hover:text-red-300 hover:bg-neutral-800"><Trash2 size={16} /></button>
              {!analysis && <button type="button" className={`${quietBtn} flex-1`} onClick={showAnalysis}>Compare with earlier</button>}
              <button type="button" className={`${primaryBtn} flex-1`} onClick={() => { setAnalysis(null); onClose(); }}>Done</button>
            </div>
            <ConfirmDialog open={confirm} onOpenChange={setConfirm} title="Delete this workout?" description="Its sets go too. This can’t be undone."
              confirmLabel="Delete" destructive onConfirm={del} />
            <SaveAsDialog open={saveAs} onOpenChange={setSaveAs} exercises={templateExercises(workout.entries)} />
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ExercisesDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [list, setList] = useState<Exercise[] | null>(null);
  const [editing, setEditing] = useState<Exercise | null>(null);
  const [name, setName] = useState('');
  const [cat, setCat] = useState<string>('push');
  const [pm, setPm] = useState<string[]>([]);
  const [sm, setSm] = useState<string[]>([]);
  const names = muscleIndex(useMuscleTree());

  const load = useCallback(async () => {
    const ex = await getJSON<Exercise[]>('/api/health/exercises?include_hidden=true', 'load your exercises');
    if (ex) setList(ex);
  }, []);
  useEffect(() => {
    let alive = true;
    const run = () => { if (alive && open) void load(); };
    run();
    return () => { alive = false; };
  }, [open, load]);

  const save = async (e: Exercise, patch: Partial<Exercise>) => {
    const next = { ...e, ...patch };
    const ok = await send('PUT', `/api/health/exercises/${e.id}`, {
      name: next.name, kind: next.kind, category: next.category, equipment: next.equipment,
      primary_muscles: next.primary_muscles, secondary_muscles: next.secondary_muscles, hidden: next.hidden,
    }, 'save that exercise');
    if (ok) { setEditing(null); void load(); }
  };

  const groups = ['push', 'pull', 'legs', 'core', 'full_body', 'cardio', 'sport'].map(c => ({ c, items: (list ?? []).filter(e => (e.kind === 'strength' ? e.category ?? 'full_body' : e.kind) === c) }));
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) setEditing(null); onOpenChange(o); }}>
      <DialogContent className="max-w-lg">
        <DialogTitle>Your exercises</DialogTitle>
        <DialogDescription>Tap one to rename it or set the muscles it works; hide the ones you don’t use. New ones are added while logging a workout.</DialogDescription>
        <div className="mt-4 max-h-[60dvh] overflow-y-auto space-y-4 -mx-1 px-1">
          {list === null && <p className="text-sm text-neutral-500">Loading…</p>}
          {groups.filter(g => g.items.length).map(g => (
            <section key={g.c}>
              <h3 className={`${sectionTitle} mb-1`}>{CATEGORY_TEXT[g.c]}</h3>
              <ul>
                {g.items.map(e => editing?.id === e.id ? (
                  <li key={e.id} className="rounded-xl border border-neutral-800 p-3 my-1 space-y-2">
                    <input className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm" value={name} maxLength={100} onChange={x => setName(x.target.value)} />
                    {e.kind === 'strength' && (
                      <div className="flex flex-wrap gap-1.5">
                        {['push', 'pull', 'legs', 'core', 'full_body'].map(c => (
                          <button key={c} type="button" onClick={() => setCat(c)}
                            className={`min-h-9 px-3 rounded-lg text-xs ${cat === c ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300'}`}>{CATEGORY_TEXT[c]}</button>
                        ))}
                      </div>
                    )}
                    <p className={`${sectionTitle} pt-1`}>Muscles worked</p>
                    <MusclePicker primary={pm} secondary={sm} onChange={(p, s) => { setPm(p); setSm(s); }} />
                    <div className="flex gap-2">
                      <button type="button" className={`${quietBtn} flex-1`} onClick={() => setEditing(null)}>Cancel</button>
                      <button type="button" className={`${primaryBtn} flex-1`} disabled={!name.trim()}
                        onClick={() => save(e, { name: name.trim(), category: e.kind === 'strength' ? cat : e.kind, primary_muscles: pm, secondary_muscles: sm })}>Save</button>
                    </div>
                  </li>
                ) : (
                  <li key={e.id} className="flex items-center gap-2 py-1">
                    <button type="button" onClick={() => { setEditing(e); setName(e.name); setCat(e.category ?? 'push'); setPm(e.primary_muscles); setSm(e.secondary_muscles); }}
                      className="flex-1 min-w-0 text-left py-1.5">
                      <span className={`block text-sm truncate ${e.hidden ? 'text-neutral-600 line-through' : 'text-neutral-200'}`}>{e.name}</span>
                      {e.primary_muscles.length > 0 && !e.hidden && (
                        <span className="block text-[11px] text-neutral-500 truncate">{e.primary_muscles.map(k => names.get(k)?.name ?? k).join(', ')}</span>
                      )}
                    </button>
                    <button type="button" onClick={() => save(e, { hidden: !e.hidden })} aria-label={e.hidden ? `Show ${e.name}` : `Hide ${e.name}`}
                      className="size-9 rounded-lg text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800 flex items-center justify-center">
                      {e.hidden ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <div className="mt-4 flex"><button type="button" className={`${quietBtn} flex-1`} onClick={() => onOpenChange(false)}>Done</button></div>
      </DialogContent>
    </Dialog>
  );
}
