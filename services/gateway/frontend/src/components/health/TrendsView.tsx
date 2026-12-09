import { useEffect, useState } from 'react';
import { CalendarRange, Info } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { kgTo, mTo, round, useUnits } from '../../lib/units';
import { addDays, CATEGORY_TEXT, getJSON, type Profile, type Workout } from './api';
import { BarChart, ChartCard, LineChart } from './charts';
import { movingAverage, SERIES, type Point } from './chartUtil';
import { CardioTrends } from './Cardio';

const RANGES = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [365, '1 year']] as const;
const METRICS = ['weight', 'body_fat', 'fat_free_mass', 'muscle_mass','steps', 'walking_distance', 'flights', 'caffeine', 'alcohol', 'water', 'creatine', 'protein_intake',
  'mood', 'energy', 'stress', 'time_outside', 'screen_time', 'sleep'];
// What each chart means, behind the ⓘ button rather than under every chart.
const ABOUT: [string, string][] = [
  ['Averages', 'At 7 and 30 days each bar is a day. At 90 days bars are weekly averages, and at a year monthly averages, of the daily totals.'],
  ['Weight', 'Dots are single weigh-ins; the line is the 7-day average, which smooths out water and food swings.'],
  ['Body fat, fat and lean mass', 'Estimated by the scale from a weak current through your feet, so single readings jump around: they’re shown as weekly averages (monthly at 90 days and up). Lean mass is everything that isn’t fat: muscle, water, bone and organs. The change is the first average in the range against the last.'],
  ['Sleep', 'Time in bed from the Health app, counted on the morning it ends. Nights with no data are left out, not counted as zero.'],
  ['Steps, distance, time outside', 'Steps and distance come from your iPhone Shortcut; time outside from your home/away history.'],
  ['Caffeine, drinks, water, creatine, protein', 'What you logged on Today. Drinks are standard drinks (14 g of alcohol), water is 8 oz glasses.'],
  ['Mood, energy and stress', 'Your check-ins, 1 to 5, averaged per day (per week at 90 days and up).'],
  ['Cardio minutes', 'Cardio and sports you logged with a time. Effort 7 and up counts double (the guideline is 150 moderate or 75 hard minutes a week); effort 1–2 doesn’t count.'],
  ['Fitness estimate', 'VO₂ max (ml/kg/min) from your fitness tests. Only the same test in the same place compares fairly; treadmill tests are drawn as dots.'],
  ['Dashed line', 'Your goal, where you’ve set one in health settings.'],
];

const fmtHours = (h: number) => { const m = Math.round(h * 60); return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} m`; };

type Daily = Record<string, Record<string, number>>;
type Grain = 'day' | 'week' | 'month';

function monday(iso: string) {
  const [y, m, d] = iso.split('-').map(Number);
  return addDays(iso, -((new Date(y, m - 1, d).getDay() + 6) % 7));
}

/** Days → points at the range's grain. 'avg' averages the days that have a value; 'perDay' is the
 *  bucket's total divided by its days (so a week of steps reads as steps per day). */
function series(daily: Daily, days: string[], metric: string, grain: Grain, agg: 'avg' | 'perDay', map = (v: number) => v): Point[] {
  if (grain === 'day') return days.map(d => ({ date: d, value: daily[d]?.[metric] === undefined ? null : map(daily[d][metric]) }));
  const key = (d: string) => (grain === 'week' ? monday(d) : `${d.slice(0, 7)}-01`);
  const buckets = new Map<string, { sum: number; n: number; days: number }>();
  for (const d of days) {
    const b = buckets.get(key(d)) ?? { sum: 0, n: 0, days: 0 };
    b.days++;
    const v = daily[d]?.[metric];
    if (v !== undefined) { b.sum += v; b.n++; }
    buckets.set(key(d), b);
  }
  return [...buckets.entries()].map(([date, b]) => ({
    date, value: b.n === 0 ? null : map(agg === 'avg' ? b.sum / b.n : b.sum / b.days),
  }));
}

export function TrendsView({ today, profile }: { today: string; profile: Profile | null }) {
  const units = useUnits();
  const [range, setRange] = useState<number>(30);
  const [daily, setDaily] = useState<Daily | null>(null);
  const [workouts, setWorkouts] = useState<Workout[]>([]);
  const [loading, setLoading] = useState(false);
  const [about, setAbout] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      const [d, w] = await Promise.all([
        getJSON<{ days: Daily }>(`/api/health/daily?metrics=${METRICS.join(',')}&days=${range}&end=${today}`, 'load your trends'),
        getJSON<Workout[]>(`/api/health/workouts?days=${range}`, 'load your workouts'),
      ]);
      if (!alive) return;
      if (d) setDaily(d.days);
      if (w) setWorkouts(w);
      setLoading(false);
    })();
    return () => { alive = false; };
  }, [range, today]);

  const days = Array.from({ length: range }, (_, i) => addDays(today, i - range + 1));
  const grain: Grain = range <= 30 ? 'day' : range <= 90 ? 'week' : 'month';
  const per = grain === 'day' ? 'per day' : grain === 'week' ? 'per day, weekly average' : 'per day, monthly average';
  const goals = profile?.goals ?? {};
  const d = daily ?? {};
  const has = (m: string) => days.some(x => d[x]?.[m] !== undefined);
  const table = (pts: Point[], fmt: (v: number) => string, head = 'Value') => ({
    head: [grain === 'day' ? 'Day' : grain === 'week' ? 'Week of' : 'Month', head],
    rows: pts.filter(p => p.value !== null).map(p => [p.date, fmt(p.value!)]).reverse(),
  });

  const weightDays = series(d, days, 'weight', 'day', 'avg', v => kgTo(v, units.weight));
  const weightAvg = movingAverage(weightDays, 7);
  const compGrain: Grain = range <= 30 ? 'week' : 'month';
  const fatPts = series(d, days, 'body_fat', compGrain, 'avg');
  // Fat and lean mass from the same weigh-in's body fat % and fat-free mass (not the day's weight,
  // which could be a different weigh-in): fat = lean × bf / (100 − bf).
  const mass: Daily = {};
  for (const x of days) {
    const bf = d[x]?.body_fat, ffm = d[x]?.fat_free_mass;
    if (bf !== undefined && ffm !== undefined && bf < 100) mass[x] = { fat: ffm * bf / (100 - bf), lean: ffm };
  }
  const fatMass = series(mass, days, 'fat', compGrain, 'avg', v => kgTo(v, units.weight));
  const leanMass = series(mass, days, 'lean', compGrain, 'avg', v => kgTo(v, units.weight));
  const change = (pts: Point[]) => {
    const vals = pts.map(p => p.value).filter((v): v is number => v !== null);
    if (vals.length < 2) return null;
    const c = vals[vals.length - 1] - vals[0];
    return `${c > 0 ? '+' : c < 0 ? '−' : '±'}${round(Math.abs(c), 1)} ${units.weight}`;
  };
  const fatChange = change(fatMass), leanChange = change(leanMass);
  const fmtW = (v: number) => `${round(v, 1)} ${units.weight}`;
  const steps = series(d, days, 'steps', grain, 'perDay');
  const outside = series(d, days, 'time_outside', grain, 'perDay');
  const sleep = series(d, days, 'sleep', grain, 'avg', v => v / 60);  // nights with data only: a missing night isn't 0
  const caffeine = series(d, days, 'caffeine', grain, 'perDay');
  const alcohol = series(d, days, 'alcohol', grain, 'perDay');
  const water = series(d, days, 'water', grain, 'perDay');
  const creatine = series(d, days, 'creatine', grain, 'perDay');
  const protein = series(d, days, 'protein_intake', grain, 'perDay');
  const dist = series(d, days, 'walking_distance', grain, 'perDay', v => mTo(v, units.distance));
  const moodGrain: Grain = range <= 30 ? 'day' : 'week';
  const mood = ['mood', 'energy', 'stress'].map((m, i) => ({
    name: m[0].toUpperCase() + m.slice(1), color: SERIES[i], points: series(d, days, m, moodGrain, 'avg'),
  }));
  const weekKeys = [...new Set(days.map(monday))];
  const perWeek: Point[] = weekKeys.map(k => ({ date: k, value: workouts.filter(w => monday(w.date) === k).length }));
  const byCat = new Map<string, number>();
  for (const w of workouts) for (const e of w.entries) if (e.kind === 'strength') byCat.set(e.category ?? 'other', (byCat.get(e.category ?? 'other') ?? 0) + e.sets.filter(s => !s.warmup && !s.drop).length);
  const catMax = Math.max(1, ...byCat.values());
  const caffTotal = days.reduce((a, x) => a + (d[x]?.caffeine ?? 0), 0);
  const alcTotal = days.reduce((a, x) => a + (d[x]?.alcohol ?? 0), 0);

  return (
    <div className={`space-y-4 transition-opacity ${loading && daily ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-center gap-1.5">
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Range">
          {RANGES.map(([n, label]) => (
            <button key={n} type="button" role="radio" aria-checked={range === n} onClick={() => { if (n !== range) { setRange(n); setLoading(true); } }}
              className={`min-h-9 px-3 rounded-lg text-xs font-medium ${range === n ? 'bg-neutral-100 text-neutral-900' : 'bg-neutral-900 border border-neutral-800 text-neutral-400 hover:text-neutral-200'}`}>
              {label}
            </button>
          ))}
        </div>
        <a href="#health/recap" className="ml-auto min-h-9 px-3 inline-flex items-center gap-1.5 rounded-lg text-xs font-medium bg-neutral-900 border border-neutral-800 text-neutral-300 hover:text-white">
          <CalendarRange size={14} /> Weekly recap
        </a>
        <button type="button" onClick={() => setAbout(true)} aria-label="What the charts show"
          className="size-9 inline-flex items-center justify-center rounded-lg text-neutral-400 hover:text-neutral-100 hover:bg-neutral-800">
          <Info size={17} />
        </button>
      </div>
      {daily === null ? <div className="h-48 rounded-2xl bg-neutral-900/60 animate-pulse" /> : (
        <div className="grid gap-4 xl:grid-cols-2 items-start">
          {has('weight') && (
            <ChartCard title={`Weight (${units.weight})`}
              table={table(weightDays, v => `${round(v, 1)} ${units.weight}`)}>
              <LineChart label="Weight" fmt={v => `${round(v, 1)} ${units.weight}`}
                series={[{ name: '7-day average', color: SERIES[0], points: weightAvg }]} dots={{ color: '#a3a3a3', points: weightDays }} />
            </ChartCard>
          )}
          {has('body_fat') && (
            <ChartCard title="Body fat (%)" subtitle={`${range <= 30 ? 'Weekly' : 'Monthly'} average`}
              table={table(fatPts, v => `${round(v, 1)}%`)}>
              <LineChart label="Body fat" fmt={v => `${round(v, 1)}%`} series={[{ name: 'Body fat', color: SERIES[0], points: fatPts }]} />
            </ChartCard>
          )}
          {Object.keys(mass).length > 0 && (
            <ChartCard title={`Fat and lean mass (${units.weight})`}
              subtitle={fatChange && leanChange ? `Fat ${fatChange} · lean ${leanChange}` : `${compGrain === 'week' ? 'Weekly' : 'Monthly'} average`}
              table={{
                head: [compGrain === 'week' ? 'Week of' : 'Month', 'Fat', 'Lean'],
                rows: fatMass.map((p, i) => [p.date, p.value, leanMass[i]?.value] as const)
                  .filter(([, f]) => f !== null).map(([date, f, l]) => [date, fmtW(f!), l == null ? '–' : fmtW(l)]).reverse(),
              }}>
              <p className="text-xs text-neutral-400 mb-1">Fat mass</p>
              <LineChart label="Fat mass" fmt={fmtW} series={[{ name: 'Fat', color: SERIES[1], points: fatMass }]} />
              <p className="text-xs text-neutral-400 mt-3 mb-1">Lean mass</p>
              <LineChart label="Lean mass" fmt={fmtW} series={[{ name: 'Lean', color: SERIES[2], points: leanMass }]} />
            </ChartCard>
          )}
          {has('steps') && (
            <ChartCard title="Steps" subtitle={`${per}${goals.steps ? ` · goal ${goals.steps.toLocaleString()}` : ''}`}
              table={table(steps, v => Math.round(v).toLocaleString())}>
              <BarChart label="Steps" points={steps} goal={goals.steps} fmt={v => Math.round(v).toLocaleString()} />
            </ChartCard>
          )}
          {has('sleep') && (
            <ChartCard title="Sleep (hours)" subtitle={grain === 'day' ? 'Time in bed' : `Time in bed, ${grain}ly average`}
              table={table(sleep, fmtHours)}>
              <BarChart label="Sleep" points={sleep} fmt={fmtHours} />
            </ChartCard>
          )}
          {has('walking_distance') && (
            <ChartCard title={`Walking distance (${units.distance})`} subtitle={per} table={table(dist, v => `${round(v, 2)} ${units.distance}`)}>
              <BarChart label="Walking distance" points={dist} fmt={v => `${round(v, 2)} ${units.distance}`} />
            </ChartCard>
          )}
          {has('time_outside') && (
            <ChartCard title="Time outside (minutes)" subtitle={`${per}${goals.outside_minutes ? ` · goal ${goals.outside_minutes}` : ''}`}
              table={table(outside, v => `${Math.round(v)} min`)}>
              <BarChart label="Time outside" points={outside} goal={goals.outside_minutes} fmt={v => `${Math.round(v)} min`} />
            </ChartCard>
          )}
          {has('caffeine') && (
            <ChartCard title="Caffeine (mg)" subtitle={`${per} · ${Math.round(caffTotal / Math.max(1, Math.ceil(range / 7))).toLocaleString()} mg a week on average`}
              table={table(caffeine, v => `${Math.round(v)} mg`)}>
              <BarChart label="Caffeine" points={caffeine} fmt={v => `${Math.round(v)} mg`} />
            </ChartCard>
          )}
          {has('alcohol') && (
            <ChartCard title="Drinks" subtitle={`${per} · ${round(alcTotal / Math.max(1, Math.ceil(range / 7)), 1)} a week on average`}
              table={table(alcohol, v => `${round(v, 1)}`)}>
              <BarChart label="Drinks" points={alcohol} fmt={v => `${round(v, 1)} drinks`} />
            </ChartCard>
          )}
          {has('water') && (
            <ChartCard title="Water (glasses)" subtitle={`${per}${goals.water_glasses ? ` · goal ${goals.water_glasses}` : ''}`}
              table={table(water, v => `${round(v, 1)}`)}>
              <BarChart label="Water" points={water} goal={goals.water_glasses} fmt={v => `${round(v, 1)} glasses`} />
            </ChartCard>
          )}
          {has('creatine') && (
            <ChartCard title="Creatine (g)" subtitle={`${per}${goals.creatine_grams ? ` · goal ${goals.creatine_grams}` : ''}`}
              table={table(creatine, v => `${round(v, 1)} g`)}>
              <BarChart label="Creatine" points={creatine} goal={goals.creatine_grams} fmt={v => `${round(v, 1)} g`} />
            </ChartCard>
          )}
          {has('protein_intake') && (
            <ChartCard title="Protein (g)" subtitle={`${per}${goals.protein_grams ? ` · goal ${goals.protein_grams}` : ''}`}
              table={table(protein, v => `${Math.round(v)} g`)}>
              <BarChart label="Protein" points={protein} goal={goals.protein_grams} fmt={v => `${Math.round(v)} g`} />
            </ChartCard>
          )}
          {(has('mood') || has('energy') || has('stress')) && (
            <ChartCard title="Mood, energy and stress" subtitle={`1–5${moodGrain === 'week' ? ', weekly average' : ''}`}
              legend={mood.map(s => ({ name: s.name, color: s.color }))}
              table={{
                head: [moodGrain === 'day' ? 'Day' : 'Week of', 'Mood', 'Energy', 'Stress'],
                rows: mood[0].points.map((p, i) => [p.date, ...mood.map(s => (s.points[i].value === null ? '–' : round(s.points[i].value!, 1)))])
                  .filter(r => r.slice(1).some(v => v !== '–')).reverse(),
              }}>
              <LineChart label="Mood, energy and stress" fmt={v => round(v, 1).toString()} domain={[1, 5]} series={mood} />
            </ChartCard>
          )}
          <CardioTrends range={range} />
          {workouts.length > 0 && (
            <ChartCard title="Workouts per week" subtitle={goals.workouts_per_week ? `goal ${goals.workouts_per_week}` : undefined}
              table={table(perWeek, v => String(v), 'Workouts')}>
              <BarChart label="Workouts per week" points={perWeek} goal={goals.workouts_per_week} fmt={v => `${v} workout${v === 1 ? '' : 's'}`} />
              {byCat.size > 0 && (
                <div className="mt-4">
                  <p className="text-xs text-neutral-500 mb-2">Sets by body part</p>
                  <ul className="space-y-1.5">
                    {[...byCat.entries()].sort((a, b) => b[1] - a[1]).map(([c, n]) => (
                      <li key={c} className="grid grid-cols-[5.5rem_1fr_2.5rem] items-center gap-2 text-xs">
                        <span className="text-neutral-400">{CATEGORY_TEXT[c] ?? c}</span>
                        <span className="h-2 rounded-full bg-blue-950"><span className="block h-full rounded-full" style={{ width: `${(n / catMax) * 100}%`, background: SERIES[0] }} /></span>
                        <span className="text-right text-neutral-300 tabular-nums">{n}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </ChartCard>
          )}
          {!METRICS.some(has) && workouts.length === 0 && (
            <p className="text-sm text-neutral-500 text-center py-10 xl:col-span-2">Nothing to chart yet. Trends fill in as you log.</p>
          )}
        </div>
      )}
      <Dialog open={about} onOpenChange={setAbout}>
        <DialogContent>
          <DialogTitle>About these charts</DialogTitle>
          <DialogDescription>Tap Table on any chart for the numbers.</DialogDescription>
          <dl className="mt-4 space-y-3 max-h-[60vh] overflow-y-auto">
            {ABOUT.map(([t, text]) => (
              <div key={t}>
                <dt className="text-sm font-medium text-neutral-200">{t}</dt>
                <dd className="text-sm text-neutral-400 mt-0.5">{text}</dd>
              </div>
            ))}
          </dl>
        </DialogContent>
      </Dialog>
    </div>
  );
}
