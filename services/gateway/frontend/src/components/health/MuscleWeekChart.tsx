import { useState } from 'react';
import { fmtSets, STATUS_COLOR, type Target } from './muscles';

const W = 240, H = 64, GAP = 2, TOP = 4;

const dayLabel = (iso: string, back: number) => {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() - back);
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
};

/** Bar path with rounded top corners (r) and a square base on the baseline. */
function bar(x: number, w: number, y: number, base: number, r: number) {
  const rr = Math.min(r, w / 2, base - y);
  if (base - y <= 0) return '';
  return `M${x},${base} V${y + rr} Q${x},${y} ${x + rr},${y} H${x + w - rr} Q${x + w},${y} ${x + w},${y + rr} V${base} Z`;
}

/** Sets in each of the last weeks (7-day windows ending on `to`, oldest first), against the
 *  group's target band. Shown only inside an opened group. */
export function MuscleWeekChart({ weekly, target, to, name }: { weekly: number[]; target: Target; to: string; name: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const n = weekly.length;
  const top = Math.max(target.max * 1.25, ...weekly, 1);
  const y = (v: number) => TOP + (H - TOP) * (1 - v / top);
  const bw = (W - GAP * (n - 1)) / n;
  const ending = (i: number) => dayLabel(to, 7 * (n - 1 - i));
  const status = (v: number) => (target.ignored ? 'ignored' : v < target.min ? 'under' : v > target.max ? 'over' : 'ok');
  const shown = hover ?? n - 1;
  const avg = weekly.reduce((a, b) => a + b, 0) / Math.max(1, n);

  return (
    <div>
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-neutral-400">Last {n} weeks</span>
        <span className="text-neutral-400 tabular-nums">
          {hover === null ? 'This week' : `Week to ${ending(shown)}`}: <span className="text-neutral-100 font-medium">{fmtSets(weekly[shown] ?? 0)}</span> sets
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-1.5 w-full h-16 overflow-visible" role="img"
        aria-label={`${name}: sets a week for the last ${n} weeks, averaging ${fmtSets(Math.round(avg * 10) / 10)}; target ${fmtSets(target.min)} to ${fmtSets(target.max)}`}
        onMouseLeave={() => setHover(null)}>
        {!target.ignored && (
          <rect x={0} width={W} y={y(target.max)} height={Math.max(0, y(target.min) - y(target.max))} fill="#404040" opacity={0.35} />
        )}
        <line x1={0} x2={W} y1={H} y2={H} stroke="#404040" strokeWidth={1} />
        {weekly.map((v, i) => {
          const x = i * (bw + GAP);
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onClick={() => setHover(hover === i ? null : i)}>
              {/* Hit target: the whole column, not just the bar. */}
              <rect x={x} width={bw} y={0} height={H} fill="transparent" />
              <path d={bar(x, bw, y(v), H, 4)} fill={STATUS_COLOR[status(v)]}
                opacity={hover === null || hover === i ? 0.9 : 0.45} />
            </g>
          );
        })}
      </svg>
      <div className="mt-1 flex justify-between text-[11px] text-neutral-500">
        <span>{ending(0)}</span>
        <span>{target.ignored ? 'Ignored' : `Shaded: target ${fmtSets(target.min)}–${fmtSets(target.max)}`}</span>
        <span>{ending(n - 1)}</span>
      </div>
      <table className="sr-only">
        <caption>{name}, sets a week</caption>
        <tbody>{weekly.map((v, i) => <tr key={i}><th>Week to {ending(i)}</th><td>{fmtSets(v)}</td></tr>)}</tbody>
      </table>
    </div>
  );
}
