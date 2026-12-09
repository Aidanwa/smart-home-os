import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import {
  Activity, Bell, BellPlus, Check, CheckCircle2, ChevronDown, ChevronUp, Circle, CircleDashed, Dumbbell, Flame, NotebookPen, Scale, Trash2, X,
} from 'lucide-react';
import { useUnits, fmtWeight, kgTo, round } from '../../lib/units';
import {
  card, dayLabel, getJSON, HEALTH_CHANGED, healthChanged, sectionTitle, send,
  type DayStatus, type Drink, type Profile, type Sample, type TaskStatus, type TodayStatus,
} from './api';
import { Celebration } from './Celebration';
import { clock, useReminders } from './reminders';
import { RecapCard } from './RecapCard';
import { CheckinDialog, CheckinIcon, DrinkButton } from './QuickLogs';
import { ActivityLogDialog } from './ActivityLog';
import { Sparkline } from './charts';
import { SERIES } from './chartUtil';
import { CardioCard, FitnessTestDue } from './Cardio';

const CELEBRATED = 'health-celebrated-day';
const TASKS_OPEN = 'health-tasks-open-day';  // the day the done tasks card was opened again
const LOG_SHOWN = 3;

// The weight card: the scale's estimates for the latest weigh-in.
const BODY = ['weight', 'body_fat', 'muscle_mass', 'bone_mass', 'body_water'] as const;
type BodyKey = typeof BODY[number];

const METRIC_NAMES: Record<string, string> = {
  caffeine: 'Caffeine', alcohol: 'Drinks', water: 'Water', creatine: 'Creatine', protein_intake: 'Protein', mood: 'Mood', energy: 'Energy', stress: 'Stress', steps: 'Steps',
  walking_distance: 'Walking distance', flights: 'Flights', walking_speed: 'Walking speed', step_length: 'Step length',
  weight: 'Weight', screen_time: 'Screen time', sleep: 'Sleep',
};
const SOURCE: Record<string, string> = { scale: 'Scale', shortcut: 'iPhone', app: 'App', assistant: 'Assistant', derived: 'Hub' };

function timeOf(iso: string) {
  return new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}

export function TodayView({ profile, go }: { profile: Profile | null; go: (path: string) => void }) {
  const units = useUnits();
  const [status, setStatus] = useState<TodayStatus | null>(null);
  const tasksReminder = useReminders().list?.reminders.find(r => r.key === 'tasks');
  const [drinks, setDrinks] = useState<Drink[]>([]);
  const [samples, setSamples] = useState<Sample[]>([]);
  const [weights, setWeights] = useState<({ date: string } & Partial<Record<BodyKey, number>>)[]>([]);
  const [unclaimed, setUnclaimed] = useState<{ id: string; measured_at: string }[]>([]);
  const [celebrate, setCelebrate] = useState(false);
  const [checkin, setCheckin] = useState(false);
  const [activity, setActivity] = useState(false);
  const [dayOpen, setDayOpen] = useState<string | null>(null);
  const [tasksOpenDay, setTasksOpenDay] = useState(() => localStorage.getItem(TASKS_OPEN));
  const [logAll, setLogAll] = useState(false);

  const load = useCallback(async () => {
    const st = await getJSON<TodayStatus>('/api/health/today?days=7', 'load today');
    if (!st) return;
    setStatus(st);
    if (st.all_done && localStorage.getItem(CELEBRATED) !== st.date) {
      localStorage.setItem(CELEBRATED, st.date);
      setCelebrate(true);
    }
    const [y, m, d] = st.date.split('-').map(Number);
    const start = new Date(y, m - 1, d).toISOString();
    const [dr, sm, wd, un] = await Promise.all([
      getJSON<{ drinks: Drink[] }>('/api/health/drinks', 'load your drinks'),
      getJSON<Sample[]>(`/api/health/samples?start=${encodeURIComponent(start)}&limit=300`, 'load today’s log'),
      getJSON<{ days: Record<string, Partial<Record<BodyKey, number>>> }>(`/api/health/daily?metrics=${BODY.join(',')}&days=30`, 'load your weight'),
      profile?.uses_scale ? getJSON<{ id: string; measured_at: string }[]>('/api/health/scale/unclaimed', 'load weigh-ins') : Promise.resolve([]),
    ]);
    if (dr) setDrinks(dr.drinks);
    if (sm) setSamples(sm.filter(x => x.date === st.date));  // the health day runs to 4 am, so drop the night before's
    if (wd) {
      const out = [];
      for (let i = 29; i >= 0; i--) {
        const dt = new Date(y, m - 1, d - i);
        const iso = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
        out.push({ date: iso, ...(wd.days[iso] ?? {}) });
      }
      setWeights(out);
    }
    if (un) setUnclaimed(un);
  }, [profile?.uses_scale]);

  useEffect(() => {
    let alive = true;
    const run = () => { if (alive) void load(); };
    run();
    const onVis = () => { if (document.visibilityState === 'visible') run(); };
    window.addEventListener(HEALTH_CHANGED, run);
    document.addEventListener('visibilitychange', onVis);
    return () => { alive = false; window.removeEventListener(HEALTH_CHANGED, run); document.removeEventListener('visibilitychange', onVis); };
  }, [load]);

  const total = (metric: string) => samples.filter(s => s.metric === metric && !s.deleted).reduce((a, s) => a + s.value, 0);

  const claim = async (id: string, mine: boolean) => {
    const ok = await send('POST', `/api/health/scale/${id}/${mine ? 'claim' : 'not-me'}`, undefined, mine ? 'claim that weigh-in' : 'hide that weigh-in');
    if (ok) { toast.success(mine ? 'Weigh-in added to yours' : 'Hidden'); healthChanged(); }
  };

  const restDay = async (on: boolean) => {
    const ok = await send(on ? 'PUT' : 'DELETE', '/api/health/rest-day', undefined, on ? 'mark a rest day' : 'undo the rest day');
    if (!ok) return;
    healthChanged();
    if (on) toast.success('Rest day', { action: { label: 'Undo', onClick: () => { void restDay(false); } } });
  };

  const removeSample = async (s: Sample) => {
    if (s.weighin_id) {
      const ok = await send('POST', `/api/health/scale/${s.weighin_id}/not-me`, undefined, 'give that weigh-in back');
      if (ok) { toast.success('Weigh-in removed: it’s unclaimed again'); healthChanged(); }
      return;
    }
    const ok = await send('DELETE', `/api/health/samples/${s.id}`, undefined, 'remove that');
    if (!ok) return;
    healthChanged();
    toast.success('Removed', {
      action: { label: 'Restore', onClick: async () => { await send('POST', `/api/health/samples/${s.id}/restore`, undefined, 'restore that'); healthChanged(); } },
    });
  };

  if (!status) {
    return <div className="space-y-3" aria-busy="true">{[0, 1, 2].map(i => <div key={i} className="h-28 rounded-2xl bg-neutral-900/60 animate-pulse" />)}</div>;
  }

  // Open tasks you can act on here (a button) first, then other open ones, then the done ones.
  const rank = (t: TodayStatus['tasks'][number]) => (t.status === 'done' ? 2 : ['workout', 'journal', 'checkin'].includes(t.key) ? 0 : 1);
  const tasks = status.tasks.filter(t => t.status !== 'off').map((t, i) => ({ t, i }))
    .sort((a, b) => rank(a.t) - rank(b.t) || a.i - b.i).map(x => x.t);
  const done = tasks.filter(t => t.status === 'done').length;
  const wvals = weights.map(w => (w.weight === undefined ? null : kgTo(w.weight, units.weight)));
  const latestIdx = [...weights.keys()].reverse().find(i => weights[i].weight !== undefined);
  const avg = (from: number, to: number) => {
    const v = weights.slice(from, to).map(w => w.weight).filter((x): x is number => x !== undefined);
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  };
  const thisWeek = avg(23, 30), lastWeek = avg(16, 23);
  // Fat, muscle and bone add up to the weight (the scale's muscle includes the water in it);
  // water is a share of the whole body, so it's only a figure, not a slice of the bar.
  const latest = latestIdx === undefined ? undefined : weights[latestIdx];
  const comp = latest?.weight !== undefined && latest.body_fat !== undefined ? (() => {
    const w = latest.weight!;
    const parts = [
      { name: 'Fat', kg: w * latest.body_fat! / 100, color: SERIES[1] },
      ...(latest.muscle_mass !== undefined ? [{ name: 'Muscle', kg: latest.muscle_mass, color: SERIES[2] }] : []),
      ...(latest.bone_mass !== undefined ? [{ name: 'Bone', kg: latest.bone_mass, color: '#a3a3a3' }] : []),
    ];
    return { w, parts, water: latest.body_water };
  })() : null;
  const weighIns = wvals.filter(v => v !== null).length;
  const tasksCollapsed = status.all_done && tasksOpenDay !== status.date;
  const openTasks = (open: boolean) => {
    if (open) localStorage.setItem(TASKS_OPEN, status.date); else localStorage.removeItem(TASKS_OPEN);
    setTasksOpenDay(open ? status.date : null);
  };
  const logRows = samples.filter(s => !s.deleted && s.metric !== 'time_outside' && s.metric !== 'rest_day' && s.metric !== 'vo2max_test' && (!s.weighin_id || s.metric === 'weight'));

  return (
    <div className="space-y-4">
      <RecapCard go={go} />
      {status.cardio?.next_test && status.cardio.next_test.status !== 'upcoming' && <FitnessTestDue next={status.cardio.next_test} go={go} />}
      {unclaimed.map(u => {
        const other = new Date(u.measured_at).toDateString() !== new Date().toDateString();
        return (
          <div key={u.id} className="flex items-center gap-3 rounded-2xl border border-blue-900/60 bg-blue-950/30 px-4 py-2.5">
            <Scale size={18} className="text-blue-300 shrink-0" />
            <p className="flex-1 min-w-0 text-sm text-neutral-200 leading-snug">
              Unmatched weigh-in · <span className="font-medium tabular-nums">{timeOf(u.measured_at)}</span>
              {other && ` ${new Date(u.measured_at).toLocaleDateString(undefined, { weekday: 'short' })}`}. Yours?
            </p>
            <button type="button" onClick={() => claim(u.id, false)}
              className="shrink-0 min-h-9 px-2.5 rounded-lg text-xs font-medium text-neutral-300 hover:bg-neutral-800">Not me</button>
            <button type="button" onClick={() => claim(u.id, true)}
              className="shrink-0 min-h-9 px-3 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-500 text-white">Mine</button>
          </div>
        );
      })}

      {/* Phones: tasks, the log buttons, weight, today's log (order-*). Wide screens: two columns,
          what you check (tasks, weight) on the left, what you tap and what it logged on the right.
          The column wrappers are display: contents on phones, so order works across them. */}
      <div className="flex flex-col gap-4 lg:grid lg:grid-cols-2 lg:items-start">
      <div className="contents lg:flex lg:flex-col lg:gap-4">
      {/* Daily tasks: once all are done, a thin bar until opened again (for that day) */}
      {tasksCollapsed ? (
        <button type="button" onClick={() => openTasks(true)} aria-expanded={false}
          className="order-1 w-full flex items-center gap-3 rounded-2xl border border-emerald-900/50 bg-emerald-500/10 px-4 py-3 text-left hover:bg-emerald-500/15">
          <CheckCircle2 size={18} className="text-emerald-300 shrink-0" />
          <span className="flex-1 min-w-0 text-sm font-medium text-emerald-200 truncate">All done today</span>
          <span className="text-xs text-emerald-300/70 tabular-nums">{done} of {tasks.length}</span>
          {status.streak > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-orange-500/10 px-2 py-0.5 text-xs font-medium text-orange-300">
              <Flame size={13} /> {status.streak}
            </span>
          )}
          <ChevronDown size={16} className="text-emerald-300/70 shrink-0" />
        </button>
      ) : (
      <section className={`${card} order-1`}>
        <div className="flex items-center justify-between gap-3">
          <h2 className={sectionTitle}>Today · {done} of {tasks.length}</h2>
          <div className="flex items-center gap-1">
            {tasksReminder && tasks.length > 0 && (
              <button type="button" onClick={() => go('settings/reminders')}
                aria-label={tasksReminder.state === 'off' ? 'Set a reminder for your daily tasks' : 'Daily tasks reminder'}
                className={`min-h-9 inline-flex items-center gap-1 rounded-full px-2.5 text-xs ${tasksReminder.state === 'off'
                  ? 'text-neutral-500 hover:text-neutral-300' : 'bg-blue-500/10 text-blue-300 hover:bg-blue-500/20'}`}>
                {tasksReminder.state === 'off' ? <><BellPlus size={14} /> Remind me</>
                  : <><Bell size={14} /> {tasksReminder.state === 'custom' ? 'Custom' : tasksReminder.settings.times.map(clock).join(', ')}</>}
              </button>
            )}
            {status.streak > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full bg-orange-500/10 px-2.5 py-1 text-xs font-medium text-orange-300">
                <Flame size={14} /> {status.streak} day{status.streak === 1 ? '' : 's'}
              </span>
            )}
            {status.all_done && (
              <button type="button" onClick={() => openTasks(false)} aria-label="Minimize today’s tasks" aria-expanded
                className="size-9 -mr-2 rounded-lg flex items-center justify-center text-neutral-500 hover:text-neutral-200 hover:bg-neutral-800">
                <ChevronUp size={16} />
              </button>
            )}
          </div>
        </div>
        {status.all_done && (
          <p className="mt-3 rounded-xl bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300 flex items-center gap-2">
            <CheckCircle2 size={16} /> All done for today.
          </p>
        )}
        <ul className="mt-3 divide-y divide-neutral-800/70">
          {tasks.map(t => {
            const progress = t.key === 'journal' ? `${t.value ?? 0} / ${t.target} words`
              : t.key === 'steps' ? `${t.value === null ? '–' : Math.round(t.value).toLocaleString()} / ${t.target?.toLocaleString()}`
              : t.key === 'outside' ? `${t.value === null ? '–' : Math.round(t.value)} / ${t.target} min`
              : t.key === 'water' ? `${+(t.value ?? 0).toFixed(1)} / ${t.target} glasses`
              : t.key === 'creatine' || t.key === 'protein' ? `${+(t.value ?? 0).toFixed(1)} / ${t.target} g`
              : t.key === 'cardio' ? (t.status === 'done' && t.value ? `${t.value} min today` : t.status === 'done' ? 'Rest day'
                : `${status.cardio.minutes} of ${status.cardio.goal} min this week`)
              : t.key === 'workout' ? (t.status === 'done'
                ? (t.value ? `${t.value} workout${t.value === 1 ? '' : 's'}` : 'Rest day')
                : `${status.week.workouts} of ${status.week.goal} this week`)
              : t.status === 'done' ? 'Done' : 'Not yet';
            const actions = t.key === 'workout' || t.key === 'cardio'
              ? (t.status === 'done' ? (t.rest_day && !t.value && t.key === 'workout' ? [{ text: 'Undo', run: () => restDay(false) }] : [])
                : [{ text: 'Rest day', run: () => restDay(true) }, t.key === 'cardio' ? { text: 'Log', run: () => setActivity(true) } : { text: 'Log', run: () => go('workouts/new') }])
              : t.status === 'done' ? []
              : t.key === 'journal' ? [{ text: 'Write', run: () => go('journal') }]
              : t.key === 'checkin' ? [{ text: 'Check in', run: () => setCheckin(true) }] : [];
            const pct = t.key === 'cardio' ? (status.cardio.goal ? Math.min(100, (status.cardio.minutes / status.cardio.goal) * 100) : null)
              : t.target && t.value !== null ? Math.min(100, (t.value / t.target) * 100) : null;
            return (
              <li key={t.key} className="flex items-center gap-3 py-3">
                <TaskIcon status={t.status} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className={`text-sm ${t.status === 'done' ? 'text-neutral-400' : 'text-neutral-100'}`}>{t.label}</span>
                    <span className="text-xs text-neutral-500 tabular-nums">{progress}</span>
                  </div>
                  {pct !== null && t.status !== 'done' && (
                    <div className="mt-1.5 h-1.5 rounded-full bg-blue-950" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={t.label}>
                      <div className="h-full rounded-full bg-blue-500" style={{ width: `${pct}%` }} />
                    </div>
                  )}
                  {t.status !== 'done' && (t.key === 'steps' || t.key === 'outside' || t.key === 'weigh_in') && (
                    <p className="text-[11px] text-neutral-600 mt-1">
                      {t.key === 'steps' ? 'Arrives from your iPhone Shortcut.' : t.key === 'outside' ? 'Counted from home/away.' : 'Step on the scale.'}
                    </p>
                  )}
                </div>
                {actions.map(a => (
                  <button key={a.text} type="button" onClick={a.run} className="shrink-0 min-h-9 px-3 rounded-lg text-xs font-medium bg-neutral-800 hover:bg-neutral-700 text-neutral-200">{a.text}</button>
                ))}
              </li>
            );
          })}
          {tasks.length === 0 && <li className="py-3 text-sm text-neutral-500">No daily tasks. Pick some in health settings.</li>}
        </ul>

        {/* The last 7 days */}
        <div className="mt-3 pt-3 border-t border-neutral-800/70">
          <div className="grid grid-cols-7 gap-1">
            {status.days.map(d => (
              <button key={d.date} type="button" onClick={() => setDayOpen(o => (o === d.date ? null : d.date))}
                aria-label={`${dayLabel(d.date, 'long')}: ${DAY_TEXT[d.status]}`} aria-expanded={dayOpen === d.date}
                className={`flex flex-col items-center gap-1 rounded-lg py-1.5 ${dayOpen === d.date ? 'bg-neutral-800/70' : 'hover:bg-neutral-800/40'}`}>
                <span className="text-[11px] text-neutral-500">{d.date === status.date ? 'Today' : dayLabel(d.date)}</span>
                <DayDot status={d.status} />
              </button>
            ))}
          </div>
          {dayOpen && (() => {
            const d = status.days.find(x => x.date === dayOpen)!;
            const entries = Object.entries(d.tasks).filter(([, s]) => s !== 'off');
            return (
              <div className="mt-2 rounded-xl bg-neutral-950/60 border border-neutral-800 p-3 text-sm">
                <p className="text-neutral-300 font-medium">{dayLabel(d.date, 'long')} · {DAY_TEXT[d.status]}</p>
                {entries.length > 0 && (
                  <ul className="mt-2 space-y-1">
                    {entries.map(([k, s]) => (
                      <li key={k} className="flex items-center justify-between gap-2">
                        <span className="text-neutral-400">{status.tasks.find(t => t.key === k)?.label ?? k}</span>
                        <span className={`text-xs ${s === 'missed' ? 'text-red-300' : s === 'done' ? 'text-emerald-300' : 'text-neutral-500'}`}>{TASK_TEXT[s]}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {d.tasks.journal === 'missed' && (
                  <button type="button" onClick={() => go(`journal/${d.date}`)} className="mt-2 text-xs text-blue-300 hover:text-blue-200">Write that day’s journal</button>
                )}
              </div>
            );
          })()}
        </div>

        {status.week.goal ? (
          <p className={`mt-3 text-xs flex items-center gap-1.5 ${status.week.behind ? 'text-amber-300' : 'text-neutral-400'}`}>
            <Dumbbell size={14} />
            {status.week.workouts} of {status.week.goal} workouts this week
            {status.week.workouts >= status.week.goal ? ' · done' : ` · ${status.week.days_left} day${status.week.days_left === 1 ? '' : 's'} left`}
            {status.week.behind && ' · can’t be reached now'}
          </p>
        ) : null}
      </section>
      )}

      <div className="order-3"><CardioCard week={status.cardio} /></div>

      {/* Weight */}
      {latestIdx !== undefined && (
        <section className={`${card} order-3`}>
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className={sectionTitle}>Weight</h2>
              <p className="mt-1 text-3xl font-semibold text-neutral-100">{fmtWeight(weights[latestIdx].weight, units.weight)}</p>
              <p className="text-xs text-neutral-500 mt-0.5">
                {weights[latestIdx].date === status.date ? 'Today' : dayLabel(weights[latestIdx].date, 'long')}
              </p>
            </div>
            {thisWeek !== null && lastWeek !== null && (
              <div className="text-right">
                <p className="text-sm font-medium text-neutral-200 tabular-nums">
                  {(() => { const dlt = kgTo(thisWeek - lastWeek, units.weight); return `${dlt > 0 ? '+' : dlt < 0 ? '−' : '±'}${Math.abs(round(dlt, 1))} ${units.weight}`; })()}
                </p>
                <p className="text-xs text-neutral-500">weekly average vs last week</p>
              </div>
            )}
          </div>
          {weighIns >= 2 && <div className="mt-3"><Sparkline values={wvals} label="Weight over the last 30 days" /></div>}
          {comp && (
            <div className="mt-4" title="Estimated by the scale">
              <div className="flex h-2.5 rounded-full overflow-hidden bg-neutral-800 gap-px" role="img"
                aria-label={`Estimated: ${comp.parts.map(p => `${p.name} ${round(p.kg / comp.w * 100, 0)}%`).join(', ')}`}>
                {comp.parts.map(p => <div key={p.name} style={{ width: `${Math.min(100, p.kg / comp.w * 100)}%`, background: p.color }} />)}
              </div>
              <dl className="mt-2.5 grid grid-cols-4 gap-2">
                {comp.parts.map(p => (
                  <div key={p.name} className="min-w-0">
                    <dt className="flex items-center gap-1.5 text-[11px] text-neutral-500"><span className="size-2 rounded-full shrink-0" style={{ background: p.color }} />{p.name}</dt>
                    <dd className="text-sm text-neutral-200 tabular-nums truncate">{round(kgTo(p.kg, units.weight), 1)} <span className="text-neutral-500 text-xs">{round(p.kg / comp.w * 100, 0)}%</span></dd>
                  </div>
                ))}
                {comp.water !== undefined && (
                  <div className="min-w-0">
                    <dt className="flex items-center gap-1.5 text-[11px] text-neutral-500"><span className="size-2 rounded-full shrink-0 border border-sky-400" />Water</dt>
                    <dd className="text-sm text-neutral-200 tabular-nums">{round(comp.water, 0)}%</dd>
                  </div>
                )}
              </dl>
            </div>
          )}
        </section>
      )}
      </div>

      <div className="contents lg:flex lg:flex-col lg:gap-4">
      {/* Quick logs */}
      <section className="order-2">
        <h2 className={`${sectionTitle} mb-2 px-1`}>Log</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2 gap-2">
          <DrinkButton kind="caffeine" drinks={drinks} today={total('caffeine')} onDrinks={setDrinks} />
          <DrinkButton kind="alcohol" drinks={drinks} today={total('alcohol')} onDrinks={setDrinks} />
          <DrinkButton kind="water" drinks={drinks} today={total('water')} onDrinks={setDrinks} />
          <DrinkButton kind="creatine" drinks={drinks} today={total('creatine')} onDrinks={setDrinks} />
          <DrinkButton kind="protein_intake" drinks={drinks} today={total('protein_intake')} onDrinks={setDrinks}
            className="sm:col-span-2 lg:col-span-1 xl:col-span-2" />
        </div>
        <div className="mt-2 grid grid-cols-4 gap-2">
          <QuickTile icon={<CheckinIcon size={20} className="text-sky-300" />} text="Check-in" onClick={() => setCheckin(true)} />
          <QuickTile icon={<Dumbbell size={20} className="text-emerald-300" />} text="Workout" onClick={() => go('workouts/new')} />
          <QuickTile icon={<Activity size={20} className="text-orange-300" />} text="Activity" onClick={() => setActivity(true)} />
          <QuickTile icon={<NotebookPen size={20} className="text-violet-300" />} text="Journal" onClick={() => go('journal')} />
        </div>
      </section>

      {/* Today's log */}
      <section className={`${card} order-4`}>
        {/* The show all/fewer toggle lives in the header, so it stays put when the list grows. */}
        <div className="flex items-center justify-between gap-3 min-h-9">
          <h2 className={sectionTitle}>Today’s log{logRows.length > LOG_SHOWN ? ` · ${logRows.length}` : ''}</h2>
          {logRows.length > LOG_SHOWN && (
            <button type="button" onClick={() => setLogAll(a => !a)} aria-expanded={logAll}
              className="-mr-2 min-h-9 px-2.5 rounded-lg text-xs font-medium text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800 flex items-center gap-1">
              {logAll ? <>Show fewer <ChevronUp size={14} /></> : <>Show all <ChevronDown size={14} /></>}
            </button>
          )}
        </div>
        {logRows.length === 0 ? <p className="mt-2 text-sm text-neutral-500">Nothing logged yet today.</p> : (
          <ul className="mt-2 divide-y divide-neutral-800/70">
            {(logAll ? logRows : logRows.slice(0, LOG_SHOWN)).map(s => (
              <li key={s.id} className="flex items-center gap-3 py-2.5">
                <span className="w-14 shrink-0 text-xs text-neutral-500 tabular-nums">{timeOf(s.start)}</span>
                <span className="flex-1 min-w-0 text-sm text-neutral-200 truncate">
                  {s.label ?? METRIC_NAMES[s.metric] ?? s.metric}
                  <span className="text-neutral-500"> · {sampleValue(s, units.weight)}</span>
                </span>
                <span className="hidden sm:inline text-[11px] text-neutral-600">{SOURCE[s.source] ?? s.source}</span>
                <button type="button" onClick={() => removeSample(s)} aria-label={s.weighin_id ? 'Remove weigh-in (not mine)' : 'Remove'}
                  title={s.weighin_id ? 'Not mine: remove this weigh-in' : 'Remove'}
                  className="shrink-0 min-h-9 px-2 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 text-xs">
                  <Trash2 size={15} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      </div>
      </div>

      <CheckinDialog open={checkin} onOpenChange={setCheckin} />
      <ActivityLogDialog open={activity} onOpenChange={setActivity} />
      <Celebration open={celebrate} onOpenChange={setCelebrate} emoji="🎉" title="All done for today"
        subtitle={status.streak > 1 ? `That’s ${status.streak} days in a row. Keep it going.` : 'Every task ticked off. Nice work.'} />
    </div>
  );
}

function sampleValue(s: Sample, wu: 'lb' | 'kg'): string {
  if (s.metric === 'weight') return fmtWeight(s.value, wu);
  if (s.metric === 'caffeine') return `${Math.round(s.value)} mg`;
  if (s.metric === 'alcohol') return `${+s.value.toFixed(1)} drink${s.value === 1 ? '' : 's'}`;
  if (s.metric === 'water') return `${+s.value.toFixed(1)} glass${s.value === 1 ? '' : 'es'}`;
  if (s.metric === 'creatine' || s.metric === 'protein_intake') return `${+s.value.toFixed(1)} g`;
  if (s.metric === 'mood' || s.metric === 'energy' || s.metric === 'stress') return `${s.value} / 5`;
  if (s.unit === 'min') return `${Math.round(s.value)} min`;
  if (s.unit === 'count') return Math.round(s.value).toLocaleString();
  return `${+s.value.toFixed(2)}${s.unit ? ` ${s.unit}` : ''}`;
}

function QuickTile({ icon, text, onClick }: { icon: React.ReactNode; text: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
      className="flex flex-col items-center justify-center gap-1.5 min-h-20 rounded-2xl border border-neutral-800 bg-neutral-900/60 hover:bg-neutral-800/60 active:bg-neutral-800">
      {icon}<span className="text-xs font-medium text-neutral-200">{text}</span>
    </button>
  );
}

const DAY_TEXT: Record<DayStatus, string> = {
  done: 'all done', partial: 'some missed', missed: 'missed', open: 'in progress', none: 'nothing to judge', before: 'before you started',
};
const TASK_TEXT: Record<TaskStatus, string> = { done: 'Done', missed: 'Missed', no_data: 'No data', open: 'Open', off: '' };

function TaskIcon({ status }: { status: TaskStatus }) {
  if (status === 'done') return <CheckCircle2 size={22} className="text-emerald-400 shrink-0" aria-label="Done" />;
  if (status === 'no_data') return <CircleDashed size={22} className="text-neutral-600 shrink-0" aria-label="No data yet" />;
  return <Circle size={22} className="text-neutral-600 shrink-0" aria-label="Not done yet" />;
}

/** Shape and icon carry the state, so it never rests on color alone. */
export function DayDot({ status }: { status: DayStatus }) {
  const base = 'size-7 rounded-full flex items-center justify-center';
  if (status === 'done') return <span className={`${base} bg-emerald-500 text-neutral-950`}><Check size={15} strokeWidth={3} /></span>;
  if (status === 'partial') return <span className={`${base} border-2 border-amber-400`} style={{ background: 'linear-gradient(90deg, #fbbf24 50%, transparent 50%)' }} />;
  if (status === 'missed') return <span className={`${base} border-2 border-red-400/80 text-red-300`}><X size={14} strokeWidth={3} /></span>;
  if (status === 'open') return <span className={`${base} border-2 border-blue-400/80`} />;
  return <span className={`${base} border border-dashed border-neutral-700`} />;
}
