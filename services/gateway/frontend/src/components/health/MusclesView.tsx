import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, ChevronDown, Info, SlidersHorizontal } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { NumberField } from '../routines/NumberField';
import { card, fieldInput, getJSON, HEALTH_CHANGED, primaryBtn, quietBtn, sectionTitle, send, type Exercise } from './api';
import { BodyMap } from './BodyMap';
import { MusclePicker } from './MusclePicker';
import { MuscleWeekChart } from './MuscleWeekChart';
import { fmtSets, sinceText, STATUS_COLOR, STATUS_TEXT, type MuscleReport, type Source } from './muscles';

const RANGES = [[7, '7 days'], [28, '4 weeks'], [90, '12 weeks']] as const;
type Group = MuscleReport['groups'][number];

/** #health/muscles: sets per muscle group against weekly targets, a body map, and balance pairs. */
export function MusclesView() {
  const [days, setDays] = useState<number>(7);
  const [report, setReport] = useState<MuscleReport | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<Group | null>(null);
  const [info, setInfo] = useState(false);
  const [fixing, setFixing] = useState<{ id: string; name: string } | null>(null);

  const load = useCallback(async () => {
    const r = await getJSON<MuscleReport>(`/api/health/muscles?days=${days}`, 'load your muscle groups');
    if (r) setReport(r);
  }, [days]);
  useEffect(() => {
    let alive = true;
    const run = () => { if (alive) void load(); };
    run();
    window.addEventListener(HEALTH_CHANGED, run);
    return () => { alive = false; window.removeEventListener(HEALTH_CHANGED, run); };
  }, [load]);

  const select = (g: string) => {
    setSelected(g);
    document.getElementById(`muscle-group-${g}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  if (!report) return <div className="h-64 rounded-2xl bg-neutral-900/60 animate-pulse" />;
  const groups = Object.fromEntries(report.groups.map(g => [g.key, { status: g.status, max: g.target.max }]));
  const counts = { under: 0, ok: 0, over: 0 } as Record<string, number>;
  report.groups.forEach(g => { counts[g.status] = (counts[g.status] ?? 0) + 1; });
  const perWeek = report.days === 7 ? '' : ' a week';

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <div className="flex rounded-full bg-neutral-900 border border-neutral-800 p-0.5" role="group" aria-label="Range">
          {RANGES.map(([d, text]) => (
            <button key={d} type="button" aria-pressed={days === d} onClick={() => setDays(d)}
              className={`min-h-9 px-3.5 rounded-full text-sm ${days === d ? 'bg-neutral-100 text-neutral-900 font-medium' : 'text-neutral-400 hover:text-neutral-200'}`}>{text}</button>
          ))}
        </div>
        <button type="button" onClick={() => setInfo(true)} aria-label="How this is counted"
          className="size-9 rounded-full flex items-center justify-center text-neutral-400 hover:text-white hover:bg-neutral-900"><Info size={16} /></button>
      </div>

      {report.unset.length > 0 && (
        <section className="rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4">
          <p className="flex items-center gap-2 text-sm text-amber-200">
            <AlertTriangle size={15} className="shrink-0" />
            {report.unset.length === 1 ? 'An exercise you logged has' : `${report.unset.length} exercises you logged have`} no muscles set, so {report.unset.length === 1 ? 'it doesn’t' : 'they don’t'} count here:
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {report.unset.map(e => (
              <button key={e.id} type="button" onClick={() => setFixing(e)}
                className="min-h-9 px-3 rounded-full bg-neutral-900 border border-neutral-700 text-sm text-neutral-100 hover:bg-neutral-800">
                {e.name} <span className="text-neutral-500">· {e.sets} set{e.sets === 1 ? '' : 's'}</span>
              </button>
            ))}
          </div>
        </section>
      )}

      <p className="text-sm text-neutral-400">
        {report.sessions} workout day{report.sessions === 1 ? '' : 's'} · {report.strength_sets} sets
        {report.easy_sets > 0 && ` (${report.easy_sets} easy, counted half)`}
        {report.active_minutes ? ` · ${report.active_minutes} min of cardio and sports (not counted below)` : ''}
        {report.days !== 7 && <span className="text-neutral-500"> · numbers are sets a week, averaged</span>}
      </p>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] items-start">
        <section className={`${card} lg:sticky lg:top-4`}>
          <BodyMap leaves={report.leaves} groups={groups} selected={selected} onSelect={select} />
          <div className="mt-3 flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-neutral-400">
            {(['under', 'ok', 'over'] as const).map(s => (
              <span key={s} className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{ background: STATUS_COLOR[s] }} />{STATUS_TEXT[s]} ({counts[s] ?? 0})
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full" style={{ background: STATUS_COLOR.none }} />Not trained</span>
          </div>
          <p className="mt-1 text-center text-[11px] text-neutral-500">Brighter = more of that group’s target. Tap a muscle for its group.</p>
        </section>

        <div className="space-y-4">
          <section>
            <h2 className={`${sectionTitle} px-1 mb-2`}>Muscle groups{perWeek && ', sets a week'}</h2>
            <ul className="space-y-2">
              {report.groups.map(g => (
                <GroupRow key={g.key} g={g} to={report.to} limits={report.limits} weekly={report.days !== 7} days={report.days}
                  open={selected === g.key} onToggle={() => setSelected(selected === g.key ? null : g.key)}
                  onEdit={() => setEditing(g)} />
              ))}
            </ul>
          </section>

          <section className={card}>
            <h2 className={`${sectionTitle} mb-3`}>Balance</h2>
            <ul className="space-y-3">
              {report.ratios.map(r => {
                const total = r.a.per_week + r.b.per_week;
                const share = total ? (r.a.per_week / total) * 100 : 50;
                const note = r.status === 'too_little' ? 'Too little to judge'
                  : r.status === 'balanced' ? 'Balanced'
                    : `${r.status === 'a_heavy' ? r.a.name : r.b.name} ${r.status === 'a_heavy'
                      ? (r.b.per_week ? `${(r.a.per_week / r.b.per_week).toFixed(1)}×` : 'only')
                      : (r.a.per_week ? `${(r.b.per_week / r.a.per_week).toFixed(1)}×` : 'only')}`;
                const warn = r.status === 'a_heavy' || r.status === 'b_heavy';
                return (
                  <li key={r.key}>
                    <div className="flex items-baseline justify-between gap-2 text-sm">
                      <span className="text-neutral-200">{r.name}</span>
                      <span className={`text-xs ${warn ? 'text-amber-300' : 'text-neutral-500'}`}>{note}</span>
                    </div>
                    <div className="mt-1.5 flex h-2 rounded-full overflow-hidden bg-neutral-800">
                      {total > 0 && <>
                        <div style={{ width: `${share}%`, background: '#60a5fa' }} />
                        <div style={{ width: `${100 - share}%`, background: '#a78bfa' }} />
                      </>}
                    </div>
                    <div className="mt-1 flex justify-between text-[11px] text-neutral-500">
                      <span>{r.a.name} {fmtSets(r.a.per_week)}</span><span>{r.b.name} {fmtSets(r.b.per_week)}</span>
                    </div>
                  </li>
                );
              })}
            </ul>
            <p className="mt-3 text-[11px] text-neutral-500">Flagged past {report.limits.ratio} : 1.</p>
          </section>
        </div>
      </div>

      <Dialog open={!!editing} onOpenChange={o => { if (!o) setEditing(null); }}>
        <DialogContent className="max-w-sm">
          {editing && <TargetForm key={editing.key} group={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); void load(); }} />}
        </DialogContent>
      </Dialog>
      <Dialog open={!!fixing} onOpenChange={o => { if (!o) setFixing(null); }}>
        <DialogContent className="max-w-lg">
          {fixing && <SetMusclesForm key={fixing.id} id={fixing.id} name={fixing.name} onClose={() => setFixing(null)}
            onSaved={() => { setFixing(null); void load(); }} />}
        </DialogContent>
      </Dialog>
      <Dialog open={info} onOpenChange={setInfo}>
        <DialogContent className="max-w-md">
          <DialogTitle>How this is counted</DialogTitle>
          <DialogDescription asChild>
            <div className="space-y-2 text-sm text-neutral-300">
              <p>Every logged strength set counts <b>1</b> for each muscle the exercise lists as a main muscle, and <b>½</b> for each one it lists as helping.</p>
              <p>A group counts each set once, at its biggest share: a curl is 1 set for Biceps, not 2 because it works the biceps and the brachialis.</p>
              <p>An exercise logged at effort {report.limits.easy_effort} or lower is <b>easy</b>: its sets count half. Each group shows how many of its sets were easy.</p>
              <p>“× a week” is how many days a week the group got at least {fmtSets(report.limits.hit_sets)} set.</p>
              <p>Targets are sets a week. They start at 10–20 for the big groups and 5–10 for the small ones; change them with the sliders button on each group.</p>
              <p>Cardio and sports don’t count as sets. Exercises with no muscles set don’t count: set them in Workouts → Exercises.</p>
            </div>
          </DialogDescription>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function GroupRow({ g, to, limits, weekly, days, open, onToggle, onEdit }: {
  g: Group; to: string; limits: MuscleReport['limits']; weekly: boolean; days: number; open: boolean; onToggle: () => void; onEdit: () => void;
}) {
  const times = g.times_per_week;
  const [part, setPart] = useState<string | null>(null);  // the muscle or head whose exercises are shown
  const togglePart = (k: string) => setPart(part === k ? null : k);
  const scale = Math.max(g.target.max * 1.5, g.per_week, 1);
  const pct = (v: number) => `${Math.min(100, (v / scale) * 100)}%`;
  const color = g.per_week <= 0 && g.status !== 'ignored' ? STATUS_COLOR.under : STATUS_COLOR[g.status];
  return (
    <li id={`muscle-group-${g.key}`} className={`${card} !p-0 ${open ? 'ring-1 ring-neutral-600' : ''}`}>
      <div className="flex items-center gap-1 pr-2">
        <button type="button" onClick={onToggle} aria-expanded={open} className="flex-1 min-w-0 text-left px-4 py-3">
          <div className="flex items-baseline justify-between gap-2">
            <span className={`text-sm font-medium ${g.status === 'ignored' ? 'text-neutral-500' : 'text-neutral-100'}`}>{g.name}</span>
            <span className="text-xs text-neutral-400 tabular-nums">
              <span className="text-neutral-100 font-medium">{fmtSets(g.per_week)}</span> / {fmtSets(g.target.min)}–{fmtSets(g.target.max)}
              <span className="ml-2" style={{ color }}>{g.status === 'ignored' ? 'Ignored' : STATUS_TEXT[g.status]}</span>
            </span>
          </div>
          <div className="relative mt-2 h-2 rounded-full bg-neutral-800">
            <div className="absolute inset-y-0 rounded-full bg-neutral-700" style={{ left: pct(g.target.min), width: `calc(${pct(g.target.max)} - ${pct(g.target.min)})` }} />
            <div className="absolute inset-y-0 left-0 rounded-full" style={{ width: pct(g.per_week), background: color, opacity: g.status === 'ignored' ? 0.4 : 0.9 }} />
          </div>
          <p className="mt-1.5 text-[11px] text-neutral-500">
            Last trained {sinceText(g.days_since)}
            {times > 0 && <> · {weekly ? `${fmtSets(times)}× a week` : `${times} day${times === 1 ? '' : 's'}`}</>}
          </p>
        </button>
        <button type="button" onClick={onEdit} aria-label={`Target for ${g.name}`}
          className="size-10 shrink-0 rounded-lg flex items-center justify-center text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800"><SlidersHorizontal size={15} /></button>
        <button type="button" onClick={onToggle} aria-label={open ? 'Hide details' : 'Show details'}
          className="size-10 shrink-0 rounded-lg flex items-center justify-center text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800">
          <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
      </div>
      {open && (
        <div className="px-4 pb-4 space-y-4 border-t border-neutral-800/70 pt-3">
          <MuscleWeekChart weekly={g.weekly} target={g.target} to={to} name={g.name} />
          <div>
            <p className="text-[11px] text-neutral-500 mb-1.5">Tap a muscle or head to see which exercises it came from.</p>
            <ul className="space-y-2">
              {g.muscles.map(m => (
                <li key={m.key}>
                  <PartRow name={m.name} anatomy={m.anatomy} perWeek={m.per_week} since={m.days_since} sources={m.exercises}
                    open={part === m.key} onToggle={() => togglePart(m.key)} days={days} limits={limits} />
                  {m.heads.length > 0 && (
                    <ul className="mt-1 pl-3 border-l border-neutral-800 space-y-0.5">
                      {m.heads.map(h => (
                        <li key={h.key}>
                          <PartRow head name={h.name} anatomy={h.anatomy} perWeek={h.per_week} since={h.days_since} sources={h.exercises}
                            open={part === h.key} onToggle={() => togglePart(h.key)} days={days} limits={limits} />
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </div>
          {g.sets <= 0 && <p className="text-xs text-neutral-500">Nothing in this range.</p>}
          {g.easy_sets > 0 && (
            <p className="text-[11px] text-neutral-500">
              Includes {g.easy_sets} easy set{g.easy_sets === 1 ? '' : 's'} (effort {limits.easy_effort} or lower), counted at half.
            </p>
          )}
          {g.could_help.length > 0 && (
            <div>
              <p className={`${sectionTitle} mb-1`}>Could help</p>
              <ul className="space-y-1">
                {g.could_help.map(e => (
                  <li key={e.name} className="flex items-baseline justify-between gap-2 text-xs">
                    <span className="text-neutral-200 min-w-0 truncate">{e.name}</span>
                    <span className="text-neutral-500 shrink-0">
                      {e.role === 'main' ? 'Main muscle' : 'Helps'}{e.times > 0 ? ` · done ${e.times}× in 12 weeks` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function TargetForm({ group, onClose, onSaved }: { group: Group; onClose: () => void; onSaved: () => void }) {
  const [min, setMin] = useState(group.target.min);
  const [max, setMax] = useState(group.target.max);
  const [ignored, setIgnored] = useState(group.target.ignored);
  const save = async (body: unknown) => {
    const ok = await send('PUT', '/api/health/muscles/targets', { targets: { [group.key]: body } }, 'save the target');
    if (ok) onSaved();
  };
  return (
    <>
      <DialogTitle>{group.name}</DialogTitle>
      <DialogDescription>Sets a week you’re aiming for. Below the least is “under”, above the most is “over”.</DialogDescription>
      <div className="mt-4 grid grid-cols-2 gap-3">
        <label className="text-xs text-neutral-400">At least
          <NumberField value={min} onChange={setMin} min={0} max={60} className={`${fieldInput} mt-1`} ariaLabel="At least" />
        </label>
        <label className="text-xs text-neutral-400">At most
          <NumberField value={max} onChange={setMax} min={0} max={60} className={`${fieldInput} mt-1`} ariaLabel="At most" />
        </label>
      </div>
      <label className="mt-4 flex items-center gap-3 text-sm text-neutral-200 min-h-11">
        <input type="checkbox" className="size-4" checked={ignored} onChange={e => setIgnored(e.target.checked)} />
        Ignore this group (never flagged)
      </label>
      <div className="mt-4 flex gap-2">
        {group.target.custom || group.target.ignored
          ? <button type="button" className={`${quietBtn} flex-1`} onClick={() => save(null)}>Reset</button>
          : <button type="button" className={`${quietBtn} flex-1`} onClick={onClose}>Cancel</button>}
        <button type="button" className={`${primaryBtn} flex-1`} disabled={max < min} onClick={() => save({ min, max, ignored })}>Save</button>
      </div>
    </>
  );
}

/** Set an exercise's muscles from the Muscles page (same save as Workouts → Exercises). */
function SetMusclesForm({ id, name, onClose, onSaved }: { id: string; name: string; onClose: () => void; onSaved: () => void }) {
  const [ex, setEx] = useState<Exercise | null>(null);
  const [pm, setPm] = useState<string[]>([]);
  const [sm, setSm] = useState<string[]>([]);
  useEffect(() => {
    let alive = true;
    void getJSON<Exercise[]>('/api/health/exercises?include_hidden=true', 'load your exercises').then(list => {
      const e = list?.find(x => x.id === id);
      if (alive && e) { setEx(e); setPm(e.primary_muscles); setSm(e.secondary_muscles); }
    });
    return () => { alive = false; };
  }, [id]);
  const save = async () => {
    if (!ex) return;
    const ok = await send('PUT', `/api/health/exercises/${ex.id}`, {
      name: ex.name, kind: ex.kind, category: ex.category, equipment: ex.equipment,
      primary_muscles: pm, secondary_muscles: sm, hidden: ex.hidden,
    }, 'save that exercise');
    if (ok) onSaved();
  };
  return (
    <>
      <DialogTitle>{name}</DialogTitle>
      <DialogDescription>Which muscles it mainly works, and which help. Its past sets count once saved.</DialogDescription>
      <div className="mt-3 max-h-[60vh] overflow-y-auto">
        {ex ? <MusclePicker primary={pm} secondary={sm} onChange={(p, s) => { setPm(p); setSm(s); }} />
          : <p className="text-xs text-neutral-500">Loading…</p>}
      </div>
      <div className="mt-4 flex gap-2">
        <button type="button" className={`${quietBtn} flex-1`} onClick={onClose}>Cancel</button>
        <button type="button" className={`${primaryBtn} flex-1`} disabled={!ex || pm.length + sm.length === 0} onClick={save}>Save</button>
      </div>
    </>
  );
}

/** One muscle or head in an opened group; tapping it lists the exercises that gave it sets. */
function PartRow({ name, anatomy, perWeek, since, sources, open, onToggle, days, limits, head = false }: {
  name: string; anatomy: string; perWeek: number; since: number | null; sources: Source[]; open: boolean;
  onToggle: () => void; days: number; limits: MuscleReport['limits']; head?: boolean;
}) {
  const can = sources.length > 0;
  return (
    <>
      <button type="button" onClick={onToggle} disabled={!can} aria-expanded={can ? open : undefined}
        className={`w-full flex items-baseline justify-between gap-2 text-left rounded-md -mx-1 px-1 ${head ? 'min-h-7 text-xs' : 'min-h-8 text-sm'} ${can ? 'hover:bg-neutral-800/60' : 'cursor-default'} ${open ? 'bg-neutral-800/60' : ''}`}>
        <span className={`min-w-0 truncate ${head ? 'text-neutral-400' : 'text-neutral-200'}`}>
          {name}{!head && anatomy !== name && <span className="text-[11px] text-neutral-500"> {anatomy}</span>}
        </span>
        <span className={`tabular-nums shrink-0 flex items-center gap-1 ${head ? 'text-neutral-500' : 'text-xs text-neutral-400'}`}>
          {fmtSets(perWeek)}{!head && ` · ${sinceText(since)}`}
          {can && <ChevronDown size={12} className={`transition-transform ${open ? 'rotate-180' : ''}`} />}
        </span>
      </button>
      {open && can && (
        <ul className="mt-1 mb-2 ml-1 rounded-lg bg-neutral-950/60 border border-neutral-800 px-3 py-2 space-y-1">
          {sources.map(e => (
            <li key={e.name} className="flex items-baseline justify-between gap-2 text-xs">
              <span className="text-neutral-200 min-w-0 truncate">{e.name}</span>
              <span className="text-neutral-500 shrink-0 tabular-nums">
                {e.role === 'main' ? 'main' : `helps, ×${limits.secondary}`}
                {e.easy_sets > 0 && ` · ${e.easy_sets} easy`}
                {' · '}<span className="text-neutral-200">{fmtSets(e.sets)}</span> set{e.sets === 1 ? '' : 's'}
              </span>
            </li>
          ))}
          {days !== 7 && <li className="text-[11px] text-neutral-500 pt-1">Totals over the {days} days, not per week.</li>}
        </ul>
      )}
    </>
  );
}
