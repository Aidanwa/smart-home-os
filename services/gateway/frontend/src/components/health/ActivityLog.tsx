// "Log activity": a sport or activity done earlier (pickleball, a hike, yoga) saved in one go as
// a finished workout: what, how long, how hard, when it ended, and notes (a score goes there).
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Plus } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';
import { NumberField } from '../routines/NumberField';
import { fieldInput, getJSON, healthChanged, send, toLocalInput, type Exercise, type Workout, type WorkoutAnalysis } from './api';
import { effortHint } from './effort';

const chip = (on: boolean) =>
  `min-h-10 px-3 rounded-lg text-sm ${on ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300 hover:bg-neutral-700'}`;

export function ActivityLogDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        {/* mounted only while open, so each opening starts blank */}
        {open && <ActivityForm close={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function ActivityForm({ close }: { close: () => void }) {
  const [sports, setSports] = useState<Exercise[] | null>(null);
  const [pick, setPick] = useState<Exercise | null>(null);
  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState('');
  const [minutes, setMinutes] = useState<number | null>(60);
  const [ended, setEnded] = useState(() => new Date().toISOString());
  const [effort, setEffort] = useState<number | null>(null);
  const [notes, setNotes] = useState('');
  const [id] = useState(() => crypto.randomUUID());  // a retried Save returns the saved one
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      const [ex, ws] = await Promise.all([
        getJSON<Exercise[]>('/api/health/exercises', 'load your activities'),
        getJSON<Workout[]>('/api/health/workouts?days=90', 'load recent workouts'),
      ]);
      if (!alive || !ex) return;
      const recent = [...new Set((ws ?? []).flatMap(w => w.entries.map(e => e.exercise_id)))];
      const rank = (e: Exercise) => { const i = recent.indexOf(e.id); return i === -1 ? 1e6 : i; };
      const list = ex.filter(e => e.kind === 'sport').sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
      setSports(list);
      if (list[0] && rank(list[0]) < 1e6) setPick(list[0]);  // the one you did last
    })();
    return () => { alive = false; };
  }, []);

  const addSport = async () => {
    const name = newName.trim();
    if (!name) return;
    const ex = await send<Exercise>('POST', '/api/health/exercises', { name, kind: 'sport', category: 'sport' }, 'add that activity');
    if (!ex) return;
    setSports(s => [ex, ...(s ?? [])]);
    setPick(ex); setAdding(false); setNewName('');
  };

  const save = async () => {
    if (!pick || !minutes) return;
    const end = new Date(ended);
    if (end.getTime() > Date.now() + 60_000) { toast.error('That’s in the future'); return; }
    const body = {
      id, started_at: new Date(end.getTime() - minutes * 60_000).toISOString(), ended_at: end.toISOString(),
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone, notes: notes.trim() || null,
      entries: [{ exercise_id: pick.id, effort, duration_s: Math.round(minutes * 60) }],
    };
    setBusy(true);
    const saved = await send<Workout>('POST', '/api/health/workouts', body, 'log that');
    setBusy(false);
    if (!saved) return;
    healthChanged();
    close();
    const a = await getJSON<WorkoutAnalysis>(`/api/health/workouts/${saved.id}/analysis`, 'compare it');
    toast.success(a?.entries[0]?.prs.includes('duration') ? `🏆 Your longest ${pick.name.toLowerCase()} session yet` : `${pick.name} logged`);
  };

  return (
    <>
        <DialogTitle>Log activity</DialogTitle>
        <DialogDescription>A sport or activity you did. It counts as a workout.</DialogDescription>
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Activity">
            {sports === null && <p className="text-sm text-neutral-500">Loading…</p>}
            {sports?.map(s => (
              <button key={s.id} type="button" role="radio" aria-checked={pick?.id === s.id} onClick={() => setPick(s)} className={chip(pick?.id === s.id)}>
                {s.name}
              </button>
            ))}
            {sports && !adding && (
              <button type="button" onClick={() => setAdding(true)} className={`${chip(false)} inline-flex items-center gap-1`}><Plus size={14} /> Other</button>
            )}
          </div>
          {adding && (
            <div className="flex gap-2">
              <input className={fieldInput} placeholder="e.g. Ultimate frisbee" value={newName} maxLength={100} autoFocus
                onChange={e => setNewName(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') void addSport(); }} />
              <button type="button" className={`${dialogButton.cancel} flex-none`} disabled={!newName.trim()} onClick={addSport}>Add</button>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="block text-xs text-neutral-500 mb-1">Minutes</span>
              <NumberField value={minutes} onChange={setMinutes} min={1} max={1440} className={fieldInput} ariaLabel="Minutes" />
            </label>
            <label className="block min-w-0">
              <span className="block text-xs text-neutral-500 mb-1">Finished</span>
              <input type="datetime-local" className={`${fieldInput} min-w-0`} value={toLocalInput(ended)}
                onChange={e => e.target.value && setEnded(new Date(e.target.value).toISOString())} />
            </label>
          </div>
          <div>
            <span className="block text-xs text-neutral-500 mb-1">Effort (1 easy – 10 all-out)</span>
            <div className="grid grid-cols-10 gap-1" role="radiogroup" aria-label="Effort">
              {Array.from({ length: 10 }, (_, i) => i + 1).map(n => (
                <button key={n} type="button" role="radio" aria-checked={effort === n} onClick={() => setEffort(effort === n ? null : n)}
                  className={`min-h-9 rounded-md text-xs tabular-nums ${effort === n ? 'bg-blue-600 text-white' : 'bg-neutral-950 border border-neutral-800 text-neutral-400 hover:bg-neutral-800'}`}>
                  {n}
                </button>
              ))}
            </div>
            <p className="mt-1.5 text-[11px] text-neutral-400">{effortHint(effort)}</p>
          </div>
          <label className="block">
            <span className="block text-xs text-neutral-500 mb-1">Notes</span>
            <textarea className={`${fieldInput} resize-none`} rows={2} maxLength={5000} placeholder="Who you played, the score…"
              value={notes} onChange={e => setNotes(e.target.value)} />
          </label>
        </div>
        <div className="mt-5 flex gap-2">
          <button type="button" className={dialogButton.cancel} onClick={close}>Cancel</button>
          <button type="button" className={dialogButton.primary} disabled={!pick || !minutes || busy} onClick={save}>Save</button>
        </div>
    </>
  );
}
