// Cardio fitness (health/cardio.py): weekly cardio minutes on Today and Trends, and the fitness test
// (#health/workouts/test) with its estimate of VO2 max. No heart-rate device needed.
import { useEffect, useState } from 'react';
import { HeartPulse, Play, Square, Timer } from 'lucide-react';
import { NumberField } from '../routines/NumberField';
import { fmtDuration, fmtPace, mTo, round, toM, useUnits } from '../../lib/units';
import { card, dayLabel, getJSON, healthChanged, primaryBtn, quietBtn, send } from './api';
import { BarChart, ChartCard, LineChart } from './charts';
import { useNowTick, type Point } from './chartUtil';

export type TestKey = 'cooper_12min' | 'run_1_5mi' | 'time_trial_5k';
export type Place = 'outdoors' | 'treadmill';
export interface NextTest {
  week: string; due_by: string; status: 'upcoming' | 'due' | 'overdue';
  test: TestKey; place: Place; last_date: string; last_vo2max: number;
}
export interface CardioWeek {
  minutes: number; goal: number | null; moderate: number; hard: number;
  days: { moderate: number; hard: number }[]; next_test: NextTest | null;
}
export interface FitnessTest {
  date: string; test: TestKey; place: Place; workout_id: string; distance_m: number | null; duration_s: number | null; vo2max: number;
}
/** A run at effort 8+ (6-60 min, a mile or more) that gives an estimate. */
export interface HardRun {
  date: string; workout_id: string; place: Place; effort: number; distance_m: number; duration_s: number;
  incline_pct: number | null; vo2max: number;
}
interface EasyPace {
  exercise_id: string; exercise: string; n: number; weeks: { week: string; pace_s_per_km: number; n: number }[];
}
interface Overview {
  weeks: { week: string; minutes: number; hard: number }[]; goal: number | null; tests: FitnessTest[];
  runs: HardRun[]; easy_pace: EasyPace[];
  estimate: { vo2max: number; date: string; source: 'run' | 'test'; days: number } | null;
  next_test: NextTest | null; this_week: CardioWeek;
  test_kinds: { key: TestKey; label: string; about: string; distance_m: number | null; duration_s: number | null }[];
  default_test: TestKey;
}

const MODERATE = '#34d399';
const HARD = '#059669';
const TEST_LABEL: Record<TestKey, string> = { cooper_12min: '12-minute run', run_1_5mi: '1.5-mile run', time_trial_5k: '5 km time trial' };
const PLACE_LABEL: Record<Place, string> = { outdoors: 'Outdoors', treadmill: 'Treadmill' };
const DAYS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];

// The same formulas as health/cardio.py, for the live estimate before saving.
function daniels(m: number, s: number) {
  const min = s / 60, v = m / min;
  return (-4.6 + 0.182258 * v + 0.000104 * v * v) / (0.8 + 0.1894393 * Math.exp(-0.012778 * min) + 0.2989558 * Math.exp(-0.1932605 * min));
}
function estimate(test: TestKey, m: number | null, s: number | null): number | null {
  if (test === 'cooper_12min') return m ? (m - 504.9) / 44.73 : null;
  if (test === 'run_1_5mi') return s ? 3.5 + 483 / (s / 60) : null;
  return s ? daniels(m ?? 5000, s) : null;
}

/** Today: this week's minutes against the goal, by day; hard minutes count double. */
export function CardioCard({ week }: { week: CardioWeek }) {
  const goal = week.goal ?? 150;
  const scale = Math.max(goal * 1.15, week.minutes, 1);
  const dayMax = Math.max(...week.days.map(d => d.moderate + 2 * d.hard), 1);
  const left = goal - week.minutes;
  return (
    <section className={card}>
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-medium text-neutral-200 flex items-center gap-2"><HeartPulse size={16} className="text-emerald-400" /> Cardio this week</h2>
        <span className="text-xs text-neutral-500">{week.minutes} of {goal} min</span>
      </div>
      <div className="relative mt-3 h-3 rounded-full bg-neutral-800 flex" role="meter" aria-valuemin={0} aria-valuemax={goal} aria-valuenow={week.minutes}
        aria-label={`Cardio ${week.minutes} of ${goal} minutes`}>
        {week.moderate > 0 && <span className="h-full rounded-l-full" style={{ width: `${(week.moderate / scale) * 100}%`, background: MODERATE }} />}
        {week.hard > 0 && <span className={`h-full ${week.moderate > 0 ? 'ml-0.5' : 'rounded-l-full'}`} style={{ width: `${(2 * week.hard / scale) * 100}%`, background: HARD }} />}
        <span className="absolute -top-1 -bottom-1 w-0.5 bg-neutral-200" style={{ left: `${(goal / scale) * 100}%` }} aria-hidden />
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-neutral-400">
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: MODERATE }} />Moderate</span>
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: HARD }} />Hard (effort 7+, counts double)</span>
      </div>
      <div className="mt-3 grid grid-cols-7 gap-1.5 text-center text-[11px] text-neutral-500">
        {week.days.map((d, i) => {
          const t = d.moderate + 2 * d.hard;
          return (
            <div key={i} title={t ? `${t} min` : undefined}>
              <div className="h-8 rounded-md bg-neutral-800/70 flex flex-col justify-end overflow-hidden">
                {d.moderate > 0 && <span style={{ height: `${(d.moderate / dayMax) * 100}%`, background: MODERATE }} />}
                {d.hard > 0 && <span style={{ height: `${(2 * d.hard / dayMax) * 100}%`, background: HARD }} />}
              </div>
              <span className="block mt-1">{DAYS[i]}</span>
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-neutral-400">
        {left <= 0 ? 'Goal met for this week.' : `${left} min to go${left <= 60 ? `: a ${Math.ceil(left / 2)}-minute hard session would cover it` : ''}.`}
      </p>
    </section>
  );
}

/** Today: the fitness test due this week (or overdue), with a button to start it. */
export function FitnessTestDue({ next, go }: { next: NextTest; go: (p: string) => void }) {
  const overdue = next.status === 'overdue';
  return (
    <section className={`${card} border-violet-500/40`}>
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-medium text-neutral-200">{overdue ? 'Fitness test overdue' : 'Fitness test this week'}</h2>
        {!overdue && <span className="text-xs text-neutral-500">by {dayLabel(next.due_by)}</span>}
      </div>
      <p className="mt-1.5 text-sm text-neutral-400">
        4 weeks since your last {TEST_LABEL[next.test]} ({PLACE_LABEL[next.place].toLowerCase()}, {next.last_vo2max}). Same test, same place.
      </p>
      <button type="button" className="mt-3 min-h-11 px-4 rounded-xl text-sm font-medium bg-violet-600 hover:bg-violet-500 text-white" onClick={() => go('workouts/test')}>
        Start test
      </button>
    </section>
  );
}

/** Trends: weekly cardio minutes against the goal, and the fitness tests. */
const TEST_COLOR = '#a78bfa', TREADMILL_COLOR = '#38bdf8', RUN_COLOR = '#d4d4d4';
const PACE_COLORS = ['#60a5fa', '#f59e0b', '#a78bfa', '#34d399'];

export function CardioTrends({ range }: { range: number }) {
  const units = useUnits();
  const [data, setData] = useState<Overview | null>(null);
  const weeks = Math.min(52, Math.max(8, Math.ceil(range / 7)));
  useEffect(() => {
    let alive = true;
    getJSON<Overview>(`/api/health/cardio?weeks=${weeks}`, 'load your cardio').then(d => { if (alive && d) setData(d); });
    return () => { alive = false; };
  }, [weeks]);
  if (!data) return null;
  const pts: Point[] = data.weeks.map(w => ({ date: w.week, value: w.minutes }));
  const anyCardio = data.weeks.some(w => w.minutes > 0);
  const last = data.tests[data.tests.length - 1];
  const sameBefore = last ? [...data.tests].reverse().find(t => t !== last && t.test === last.test && t.place === last.place) : undefined;

  // Fitness estimate: tests (outdoors as a line, treadmill as big dots) and hard runs (small dots), on one date axis.
  const first = data.weeks[0]?.week ?? '';
  const tests = data.tests.filter(t => t.date >= first);
  const dates = [...new Set([...tests.map(t => t.date), ...data.runs.map(r => r.date)])].sort();
  const best = (list: { date: string; vo2max: number }[], d: string) => {
    const v = list.filter(x => x.date === d).map(x => x.vo2max);
    return v.length ? Math.max(...v) : null;
  };
  const outdoorTests = tests.filter(t => t.place === 'outdoors'), treadmillTests = tests.filter(t => t.place === 'treadmill');
  const est = data.estimate;
  const estLine = est ? `about ${round(est.vo2max, 1)} now (best of ${est.days / 7} weeks, ${est.source === 'test' ? 'a fitness test' : 'a hard run'} on ${dayLabel(est.date)})` : '';
  const change = sameBefore ? `${last.vo2max >= sameBefore.vo2max ? '+' : '−'}${round(Math.abs(last.vo2max - sameBefore.vo2max), 1)} since the last ${TEST_LABEL[last.test]}` : '';
  const runText = (r: HardRun) => `${round(mTo(r.distance_m, units.distance), 2)} ${units.distance} in ${fmtDuration(r.duration_s)}${r.place === 'treadmill' ? `, treadmill${r.incline_pct ? ` ${r.incline_pct}%` : ''}` : ''}`;
  const rows = [
    ...tests.map(t => ({ date: t.date, from: `${TEST_LABEL[t.test]} · ${PLACE_LABEL[t.place]}`, v: t.vo2max })),
    ...data.runs.map(r => ({ date: r.date, from: `Hard run (${r.effort}) · ${runText(r)}`, v: r.vo2max })),
  ].sort((a, b) => b.date.localeCompare(a.date));

  // Easy pace: weekly median at effort 4-5, per exercise, in the reader's unit (s per km or mi).
  const perUnit = (sPerKm: number) => (units.distance === 'mi' ? sPerKm * 1.609344 : sPerKm);
  const clockFmt = (s: number) => { const n = Math.round(s); return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`; };
  const paces = data.easy_pace.slice(0, PACE_COLORS.length);
  const weekDates = data.weeks.map(w => w.week);

  return (
    <>
      {anyCardio && (
        <ChartCard title="Cardio minutes per week" subtitle={`hard minutes count double${data.goal ? ` · goal ${data.goal}` : ''}`}
          table={{ head: ['Week of', 'Minutes', 'Hard'], rows: data.weeks.map(w => [w.week, w.minutes, w.hard]).reverse() }}>
          <BarChart label="Cardio minutes per week" points={pts} goal={data.goal} fmt={v => `${Math.round(v)} min`} />
        </ChartCard>
      )}
      {dates.length > 0 && (
        <ChartCard title="Fitness estimate (VO₂ max)"
          subtitle={['ml/kg/min', estLine, change].filter(Boolean).join(' · ')}
          legend={[
            ...(outdoorTests.length ? [{ name: 'Test outdoors', color: TEST_COLOR }] : []),
            ...(treadmillTests.length ? [{ name: 'Test on a treadmill', color: TREADMILL_COLOR, kind: 'rect' as const }] : []),
            ...(data.runs.length ? [{ name: 'Hard run', color: RUN_COLOR, kind: 'rect' as const }] : []),
          ]}
          table={{ head: ['Date', 'From', 'VO₂ max'], rows: rows.map(r => [r.date, r.from, r.v]) }}>
          <LineChart label="Fitness estimate" fmt={v => round(v, 1).toString()}
            series={[{ name: 'Test outdoors', color: TEST_COLOR, connect: true, points: dates.map(d => ({ date: d, value: best(outdoorTests, d) })) }]}
            dots={[
              { name: 'Test on a treadmill', color: TREADMILL_COLOR, r: 4.5, opacity: 1, points: dates.map(d => ({ date: d, value: best(treadmillTests, d) })) },
              { name: 'Hard run', color: RUN_COLOR, opacity: 0.7, points: dates.map(d => ({ date: d, value: best(data.runs, d) })) },
            ]} />
          <p className="mt-2 text-xs text-neutral-500">
            Runs and treadmill runs at effort 8 or more, 6 to 60 minutes and at least a mile, count. Tests are the most reliable.
          </p>
        </ChartCard>
      )}
      {paces.length > 0 && (
        <ChartCard title="Easy pace" subtitle={`weekly median at effort 4–5 · lower is fitter`}
          legend={paces.map((p, i) => ({ name: p.exercise, color: PACE_COLORS[i] }))}
          table={{ head: ['Week of', ...paces.map(p => p.exercise)],
            rows: [...weekDates].reverse().map(w => [w, ...paces.map(p => {
              const x = p.weeks.find(y => y.week === w);
              return x ? fmtPace(x.pace_s_per_km, units.distance) : '–';
            })]) }}>
          <LineChart label="Easy pace" fmt={v => `${clockFmt(v)} /${units.distance}`} yFmt={clockFmt}
            series={paces.map((p, i) => ({ name: p.exercise, color: PACE_COLORS[i], connect: true,
              points: weekDates.map(w => { const x = p.weeks.find(y => y.week === w); return { date: w, value: x ? perUnit(x.pace_s_per_km) : null }; }) }))} />
          <p className="mt-2 text-xs text-neutral-500">If the same easy effort gets faster, you’re getting fitter, even without hard runs.</p>
        </ChartCard>
      )}
    </>
  );
}

// ---------------------------------------------------------------- the test itself

const RUN_KEY = 'health-fitness-test';
const clock = (s: number) => { const n = Math.round(s); return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`; };
interface Run { id: string; test: TestKey; place: Place; started: number; stopped: number | null }

function readRun(): Run | null {
  try { return JSON.parse(localStorage.getItem(RUN_KEY) ?? 'null'); } catch { return null; }
}
function writeRun(r: Run | null) {
  try { if (r) localStorage.setItem(RUN_KEY, JSON.stringify(r)); else localStorage.removeItem(RUN_KEY); } catch { /* private mode */ }
}

export function FitnessTestView({ onClose }: { onClose: () => void }) {
  const units = useUnits();
  const [data, setData] = useState<Overview | null>(null);
  const [run, setRun] = useState<Run | null>(readRun);
  const [test, setTest] = useState<TestKey | null>(run?.test ?? null);
  const [place, setPlace] = useState<Place | null>(run?.place ?? null);
  const [entering, setEntering] = useState(false);
  const [dist, setDist] = useState<number | null>(null);
  const [mins, setMins] = useState<number | null>(null);
  const [secs, setSecs] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<{ vo2max: number } | null>(null);
  const now = useNowTick(250, !!run && run.stopped === null);

  useEffect(() => {
    getJSON<Overview>('/api/health/cardio?weeks=1', 'load your fitness tests').then(d => {
      if (!d) return;
      setData(d);
      const last = d.tests[d.tests.length - 1];
      setTest(t => t ?? last?.test ?? d.default_test);
      setPlace(p => p ?? last?.place ?? 'outdoors');
    });
  }, []);

  const t = test ?? 'cooper_12min', pl = place ?? 'outdoors';
  const timed = t === 'cooper_12min';
  const elapsed = run ? ((run.stopped ?? now) - run.started) / 1000 : 0;
  const remaining = Math.max(0, 720 - elapsed);
  const timeUp = !!run && timed && remaining === 0;
  const prev = data ? [...data.tests].reverse().find(x => x.test === t && x.place === pl) : undefined;

  const start = () => {
    const r: Run = { id: crypto.randomUUID(), test: t, place: pl, started: Date.now(), stopped: null };
    writeRun(r); setRun(r); setEntering(false);
    if (timed) void send('POST', '/api/health/rest-timer', { seconds: 720, kind: 'test' }, 'start the test timer');
  };
  const stop = () => {
    if (!run) return;
    const r = { ...run, stopped: Date.now() };
    writeRun(r); setRun(r); setEntering(true);
    if (timed) void send('DELETE', '/api/health/rest-timer', undefined, 'stop the test timer');
    else { const s = Math.round((r.stopped - r.started) / 1000); setMins(Math.floor(s / 60)); setSecs(s % 60); }
  };
  const cancel = () => {
    if (run && timed && run.stopped === null) void send('DELETE', '/api/health/rest-timer', undefined, 'stop the test timer');
    writeRun(null); setRun(null); setEntering(false);
  };

  const meters = timed ? (dist ? toM(dist, units.distance) : null) : (t === 'run_1_5mi' ? 1.5 * 1609.344 : 5000);
  const seconds = timed ? 720 : (mins !== null || secs !== null ? (mins ?? 0) * 60 + (secs ?? 0) : null);
  const est = estimate(t, meters, seconds);
  const plausible = est !== null && est >= 10 && est <= 95;

  const save = async () => {
    if (!plausible) return;
    setSaving(true);
    const res = await send<{ workout_id: string; vo2max: number }>('POST', '/api/health/fitness-test', {
      id: run?.id ?? crypto.randomUUID(), test: t, place: pl,
      distance_m: timed ? meters : null, duration_s: timed ? null : seconds,
      ended_at: run?.stopped ? new Date(run.stopped).toISOString() : null,
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    }, 'save your fitness test');
    setSaving(false);
    if (!res) return;
    writeRun(null); setRun(null); setSaved({ vo2max: res.vo2max }); healthChanged();
  };

  if (saved) {
    const diff = prev ? saved.vo2max - prev.vo2max : null;
    return (
      <div className={`${card} text-center py-8 space-y-2`}>
        <p className="text-sm text-neutral-400">Your estimate</p>
        <p className="text-5xl font-semibold tabular-nums text-neutral-50">{saved.vo2max}</p>
        <p className="text-sm text-neutral-400">VO₂ max, ml/kg/min
          {diff !== null && <> · <span className={diff >= 0 ? 'text-emerald-400' : 'text-amber-300'}>{diff >= 0 ? '+' : '−'}{round(Math.abs(diff), 1)}</span> since {dayLabel(prev!.date)}</>}
        </p>
        <p className="text-xs text-neutral-500">Saved as a run. Your next test is due in 4 weeks; Today will show it.</p>
        <button type="button" className={`${primaryBtn} mt-3`} onClick={onClose}>Done</button>
      </div>
    );
  }

  const choice = (on: boolean) => `min-h-11 px-3 rounded-xl border text-sm text-left ${on ? 'border-emerald-500 bg-emerald-500/10 text-neutral-100' : 'border-neutral-800 bg-neutral-950 text-neutral-300 hover:border-neutral-700'}`;
  const locked = !!run;
  return (
    <div className="space-y-4 max-w-xl">
      <section className={card}>
        <h2 className="text-sm font-medium text-neutral-200">Fitness test</h2>
        <p className="mt-1 text-xs text-neutral-500">An all-out run that estimates your VO₂ max. Warm up for 10 minutes first, and skip it if you’re ill or injured.</p>
        <div className="mt-3 grid gap-2">
          {(data?.test_kinds ?? []).map(k => (
            <button key={k.key} type="button" disabled={locked} aria-pressed={t === k.key} className={choice(t === k.key)} onClick={() => setTest(k.key)}>
              <span className="block font-medium">{k.label}</span>
              <span className="block text-xs text-neutral-500">{k.about}</span>
            </button>
          ))}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          {(['outdoors', 'treadmill'] as Place[]).map(p => (
            <button key={p} type="button" disabled={locked} aria-pressed={pl === p} className={choice(pl === p)} onClick={() => setPlace(p)}>{PLACE_LABEL[p]}</button>
          ))}
        </div>
        {pl === 'treadmill' && <p className="mt-2 text-xs text-neutral-400">Set the incline to 1% (it makes up for having no wind) and read the {timed ? 'distance' : 'time'} off the console.</p>}
        {prev && <p className="mt-2 text-xs text-neutral-500">Last time ({dayLabel(prev.date)}): {prev.vo2max}{prev.distance_m && timed ? `, ${round(mTo(prev.distance_m, units.distance), 2)} ${units.distance}` : prev.duration_s && !timed ? `, ${fmtDuration(prev.duration_s)}` : ''}</p>}
      </section>

      <section className={card}>
        {run && !(entering || timeUp) ? (
          <div className="text-center">
            <p className="text-xs text-neutral-500">{timed ? 'Time left' : 'Time'}</p>
            <p className="text-6xl font-semibold tabular-nums text-neutral-50 my-2" role="timer" aria-live="off">{clock(timed ? remaining : elapsed)}</p>
            <div className="flex justify-center gap-2">
              <button type="button" className={`${primaryBtn} flex items-center gap-2`} onClick={stop}><Square size={14} /> {timed ? 'Stop early' : 'Finish'}</button>
              <button type="button" className={quietBtn} onClick={cancel}>Cancel</button>
            </div>
            {timed && <p className="mt-2 text-xs text-neutral-500">Your phone gets a “Time’s up” notification at 12:00 even if the app is in the background.</p>}
          </div>
        ) : !(entering || timeUp) ? (
          <div className="flex flex-wrap gap-2">
            <button type="button" className={`${primaryBtn} flex items-center gap-2`} onClick={start}><Play size={16} /> Start {timed ? '12:00 countdown' : 'stopwatch'}</button>
            <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => setEntering(true)}><Timer size={16} /> Enter a result</button>
          </div>
        ) : (
          <div className="space-y-3">
            {timeUp && <p className="text-sm font-medium text-emerald-400">Time’s up. Note your distance.</p>}
            {timed ? (
              <label className="block">
                <span className="block text-xs text-neutral-500 mb-1">Distance in 12 minutes ({units.distance})</span>
                <NumberField value={dist} onChange={setDist} min={0} max={10} ariaLabel="Distance" className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5 text-base text-neutral-100" />
              </label>
            ) : (
              <div>
                <span className="block text-xs text-neutral-500 mb-1">Time for {t === 'run_1_5mi' ? '1.5 miles' : '5 km'}</span>
                <div className="grid grid-cols-2 gap-2">
                  <NumberField value={mins} onChange={setMins} min={0} max={120} integer ariaLabel="Minutes" placeholder="min" className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5 text-base text-neutral-100" />
                  <NumberField value={secs} onChange={setSecs} min={0} max={59} integer ariaLabel="Seconds" placeholder="sec" className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5 text-base text-neutral-100" />
                </div>
              </div>
            )}
            <div className="flex items-baseline justify-between">
              <span className="text-sm text-neutral-400">Estimate</span>
              <span className="text-2xl font-semibold tabular-nums text-neutral-50">{est !== null && plausible ? round(est, 1) : '–'}</span>
            </div>
            {est !== null && !plausible && <p className="text-xs text-amber-300">That doesn’t look right. Check the {timed ? 'distance' : 'time'}.</p>}
            <div className="flex gap-2">
              <button type="button" className={primaryBtn} disabled={!plausible || saving} onClick={save}>Save test</button>
              <button type="button" className={quietBtn} onClick={cancel}>Cancel</button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
