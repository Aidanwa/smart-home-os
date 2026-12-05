import { Trophy, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { fmtDistance, fmtDuration, fmtPace, kgTo, round, useUnits } from '../../lib/units';
import type { EntryAnalysis, WorkoutAnalysis } from './api';
import { dayLabel, fmtMinutes } from './api';

const PR_TEXT: Record<EntryAnalysis['prs'][number], string> = {
  e1rm: 'Best estimated 1-rep max', top_weight: 'Heaviest weight', volume: 'Most volume', reps: 'Most reps in a set',
  pace: 'Fastest pace', distance: 'Longest distance', duration: 'Longest session',
};


function Change({ value, text, goodWhenUp = true }: { value: number | null | undefined; text: string; goodWhenUp?: boolean }) {
  if (value === null || value === undefined) return null;
  const up = value > 0, flat = Math.abs(value) < 0.05;
  const good = flat ? null : up === goodWhenUp;
  const Icon = flat ? Minus : up ? TrendingUp : TrendingDown;
  return (
    <span className={`inline-flex items-center gap-1 ${good === null ? 'text-neutral-400' : good ? 'text-emerald-300' : 'text-neutral-400'}`}>
      <Icon size={13} /> {text}
    </span>
  );
}

export function WorkoutAnalysisView({ a }: { a: WorkoutAnalysis }) {
  const units = useUnits();
  const w = (kg: number | null | undefined, d = 0) => (kg ? `${round(kgTo(kg, units.weight), d).toLocaleString()} ${units.weight}` : '–');
  const strength = a.entries.filter(e => e.kind === 'strength');
  const measured = a.entries.filter(e => e.kind !== 'sport');  // a game's time isn't "better" or "worse"
  return (
    <div className="mt-5 space-y-3 text-left">
      <div className={`grid ${measured.length ? 'grid-cols-3' : 'grid-cols-2'} gap-2 text-center`}>
        <Stat label="Records" value={String(a.prs)} />
        {measured.length > 0 && <Stat label="Up vs last time" value={`${a.improved} of ${measured.filter(e => !e.first_time).length || measured.length}`} />}
        <Stat label={strength.length ? 'Volume' : 'Time'} value={strength.length ? w(a.total_volume_kg) : fmtDuration(a.duration_s)} />
      </div>
      <ul className="space-y-2">
        {a.entries.map(e => (
          <li key={e.exercise_id + e.exercise} className="rounded-xl border border-neutral-800 bg-neutral-950/60 p-3">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-sm font-medium text-neutral-100">{e.exercise}</span>
              {e.last && <span className="text-[11px] text-neutral-500">vs {dayLabel(e.last.date, 'long')}</span>}
            </div>
            {e.prs.length > 0 && (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {e.prs.map(p => (
                  <span key={p} className="inline-flex items-center gap-1 rounded-full bg-amber-400/10 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                    <Trophy size={12} /> {PR_TEXT[p]}
                  </span>
                ))}
              </div>
            )}
            <div className="mt-2 text-xs text-neutral-300 space-y-1">
              {e.first_time ? (
                <p className="text-neutral-400">First time logged. This is your baseline for next time.</p>
              ) : e.kind === 'sport' ? (
                <>
                  <p>{fmtMinutes(e.now.duration_s)}</p>
                  {e.changes.duration_pct !== null && e.changes.duration_pct !== undefined && (
                    <p className="text-neutral-400">{e.changes.duration_pct > 0 ? '+' : ''}{e.changes.duration_pct}% time vs last time</p>
                  )}
                </>
              ) : e.kind === 'cardio' ? (
                <>
                  <p>{fmtDistance(e.now.distance_m, units.distance)} in {fmtDuration(e.now.duration_s)} · {fmtPace(e.now.pace_s_per_km, units.distance)}</p>
                  <p className="flex flex-wrap gap-x-3 gap-y-1">
                    <Change value={e.changes.pace_s_per_km === null || e.changes.pace_s_per_km === undefined ? null : -e.changes.pace_s_per_km}
                      text={e.changes.pace_s_per_km ? `${Math.abs(Math.round(e.changes.pace_s_per_km * (units.distance === 'mi' ? 1.609344 : 1)))} s/${units.distance} ${e.changes.pace_s_per_km < 0 ? 'faster' : 'slower'}` : 'same pace'} />
                    <Change value={e.changes.distance_pct} text={`${e.changes.distance_pct && e.changes.distance_pct > 0 ? '+' : ''}${e.changes.distance_pct ?? 0}% distance`} />
                  </p>
                </>
              ) : (
                <>
                  <p>
                    {e.now.sets} set{e.now.sets === 1 ? '' : 's'} · {e.now.reps} reps
                    {e.now.top_weight_kg ? ` · top ${w(e.now.top_weight_kg, 1)}` : ''}
                    {e.now.e1rm_kg ? ` · est. 1RM ${w(e.now.e1rm_kg)}` : ''}
                  </p>
                  <p className="flex flex-wrap gap-x-3 gap-y-1">
                    {e.changes.top_weight_kg !== null && e.changes.top_weight_kg !== undefined && (
                      <Change value={e.changes.top_weight_kg}
                        text={`${e.changes.top_weight_kg > 0 ? '+' : e.changes.top_weight_kg < 0 ? '−' : '±'}${Math.abs(round(kgTo(e.changes.top_weight_kg, units.weight), 1))} ${units.weight} top set`} />
                    )}
                    <Change value={e.changes.volume_pct} text={`${e.changes.volume_pct && e.changes.volume_pct > 0 ? '+' : ''}${e.changes.volume_pct ?? 0}% volume`} />
                    {!e.now.top_weight_kg && <Change value={e.changes.reps} text={`${(e.changes.reps ?? 0) > 0 ? '+' : ''}${e.changes.reps ?? 0} reps`} />}
                  </p>
                  {e.last && (
                    <p className="text-neutral-500">
                      Last time: {e.last.sets}×{e.last.sets ? Math.round((e.last.reps ?? 0) / e.last.sets) : 0}
                      {e.last.top_weight_kg ? ` up to ${w(e.last.top_weight_kg, 1)}` : ''}
                    </p>
                  )}
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      <p className="text-[11px] text-neutral-600">Estimated 1-rep max uses the Epley formula; it’s a guide, least reliable above 12 reps.</p>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-neutral-950/60 border border-neutral-800 px-2 py-2.5">
      <div className="text-base font-semibold text-neutral-100 truncate">{value}</div>
      <div className="text-[11px] text-neutral-500">{label}</div>
    </div>
  );
}
