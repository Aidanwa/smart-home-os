// Small SVG charts for the Health tab, no chart library. Dark-mode steps of the reference palette
// (dataviz skill), checked against the card surface: blue, orange, aqua pass all-pairs.
// Marks: 2px lines, bars <= 24px with 4px rounded tops, 8px dots with a 2px surface ring,
// hairline solid grid. Every chart has a hover/focus readout and a table view.
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { compact, SERIES, type Point } from './chartUtil';

const SURFACE = '#101010';
const GRID = '#262626';
const AXIS_TEXT = '#8a8a8a';
const H = 170;
const PAD = { top: 12, right: 12, bottom: 24, left: 44 };


function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** Clean tick values from 0 (or lo) to just above hi. */
function ticks(lo: number, hi: number, n = 4): number[] {
  if (hi <= lo) hi = lo + 1;
  const raw = (hi - lo) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) ?? raw;
  const start = Math.floor(lo / step) * step;
  const out: number[] = [];
  for (let v = start; v <= hi + step * 0.5 && out.length < 8; v += step) out.push(Math.round(v * 1e6) / 1e6);
  return out;
}


function shortDate(iso: string) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

/** A few evenly spaced date labels along the bottom. */
function xLabels(dates: string[], x: (i: number) => number, width: number) {
  const n = Math.max(2, Math.min(6, Math.floor(width / 80)));
  const idx = dates.length <= n ? dates.map((_, i) => i)
    : Array.from({ length: n }, (_, k) => Math.round(k * (dates.length - 1) / (n - 1)));
  return idx.map(i => (
    <text key={i} x={x(i)} y={H - 6} fill={AXIS_TEXT} fontSize={11} textAnchor={i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'}>
      {shortDate(dates[i])}
    </text>
  ));
}

function YAxis({ values, y, width, fmt }: { values: number[]; y: (v: number) => number; width: number; fmt: (v: number) => string }) {
  return (
    <>
      {values.map(v => (
        <g key={v}>
          <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} stroke={GRID} strokeWidth={1} />
          <text x={PAD.left - 6} y={y(v) + 4} fill={AXIS_TEXT} fontSize={11} textAnchor="end" style={{ fontVariantNumeric: 'tabular-nums' }}>{fmt(v)}</text>
        </g>
      ))}
    </>
  );
}

function Tooltip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  const left = Math.min(Math.max(x - 70, 0), Math.max(0, width - 150));
  return (
    <div className="pointer-events-none absolute top-0 z-10 w-[150px] rounded-lg border border-neutral-700 bg-neutral-900/95 px-2.5 py-1.5 text-xs shadow-xl"
      style={{ left }}>
      {children}
    </div>
  );
}

/** The frame shared by every chart: title, optional legend, chart or table. */
export function ChartCard({ title, subtitle, legend, table, children }: {
  title: string; subtitle?: string; legend?: { name: string; color: string; kind?: 'line' | 'rect' }[];
  table: { head: string[]; rows: (string | number)[][] }; children: ReactNode;
}) {
  const [showTable, setShowTable] = useState(false);
  return (
    <section className="bg-neutral-900/40 border border-neutral-800 rounded-2xl p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <h3 className="text-sm font-medium text-neutral-200">{title}</h3>
          {subtitle && <p className="text-xs text-neutral-500 mt-0.5">{subtitle}</p>}
        </div>
        <button type="button" onClick={() => setShowTable(t => !t)}
          className="shrink-0 min-h-9 px-2.5 rounded-lg text-xs text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800">
          {showTable ? 'Chart' : 'Table'}
        </button>
      </div>
      {legend && legend.length > 1 && !showTable && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 mb-2 text-xs text-neutral-400">
          {legend.map(l => (
            <span key={l.name} className="inline-flex items-center gap-1.5">
              {l.kind === 'rect' ? <span className="size-2.5 rounded-sm" style={{ background: l.color }} />
                : <span className="h-0.5 w-3.5 rounded" style={{ background: l.color }} />}
              {l.name}
            </span>
          ))}
        </div>
      )}
      {showTable ? (
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-xs" style={{ fontVariantNumeric: 'tabular-nums' }}>
            <thead><tr>{table.head.map(h => <th key={h} className="text-left font-medium text-neutral-500 pb-1.5 pr-3">{h}</th>)}</tr></thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i} className="border-t border-neutral-800/70">
                  {r.map((c, j) => <td key={j} className="py-1.5 pr-3 text-neutral-300">{c}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : children}
    </section>
  );
}

/** Daily bars, one color, with an optional goal line. */
export function BarChart({ points, fmt, goal, label }: { points: Point[]; fmt: (v: number) => string; goal?: number | null; label: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(goal ?? 0, ...points.map(p => p.value ?? 0), 1);
  const yt = ticks(0, max);
  const top = yt[yt.length - 1];
  const inner = Math.max(1, width - PAD.left - PAD.right);
  const band = inner / Math.max(1, points.length);
  const bw = Math.max(2, Math.min(24, band - 2));
  const x = (i: number) => PAD.left + band * i + band / 2;
  const y = (v: number) => PAD.top + (H - PAD.top - PAD.bottom) * (1 - v / top);
  const base = y(0);
  return (
    <div ref={ref} className="relative" onPointerLeave={() => setHover(null)}>
      {width > 0 && (
        <svg width={width} height={H} role="img" aria-label={label}>
          <YAxis values={yt} y={y} width={width} fmt={compact} />
          {goal ? <line x1={PAD.left} x2={width - PAD.right} y1={y(goal)} y2={y(goal)} stroke="#a3a3a3" strokeWidth={1} /> : null}
          {points.map((p, i) => {
            const v = p.value ?? 0;
            const h = Math.max(0, base - y(v));
            const r = Math.min(4, h, bw / 2);
            const x0 = x(i) - bw / 2;
            const d = h <= 0 ? '' : `M${x0},${base} V${base - h + r} Q${x0},${base - h} ${x0 + r},${base - h} H${x0 + bw - r} Q${x0 + bw},${base - h} ${x0 + bw},${base - h + r} V${base} Z`;
            return (
              <g key={p.date}>
                {d && <path d={d} fill={SERIES[0]} opacity={hover === null || hover === i ? 1 : 0.55} />}
                <rect x={PAD.left + band * i} y={PAD.top} width={band} height={H - PAD.top - PAD.bottom} fill="transparent"
                  tabIndex={0} aria-label={`${shortDate(p.date)}: ${p.value === null ? 'no data' : fmt(v)}`}
                  onPointerEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
              </g>
            );
          })}
          {xLabels(points.map(p => p.date), x, width)}
        </svg>
      )}
      {hover !== null && points[hover] && (
        <Tooltip x={x(hover)} width={width}>
          <div className="font-semibold text-neutral-100">{points[hover].value === null ? 'No data' : fmt(points[hover].value!)}</div>
          <div className="text-neutral-500">{shortDate(points[hover].date)}{goal ? ` · goal ${fmt(goal)}` : ''}</div>
        </Tooltip>
      )}
    </div>
  );
}

/** Points drawn without a line. name: shown in the readout (only on days it has a value); r: a bigger, solid dot. */
interface Dots { color: string; points: Point[]; name?: string; r?: number; opacity?: number }

/** One or more lines over the same days (gaps where there's no value), crosshair readout. */
export function LineChart({ series, fmt, domain, label, dots, yFmt }: {
  /** connect: draw across days with no value instead of breaking the line. */
  series: { name: string; color: string; points: Point[]; connect?: boolean }[]; fmt: (v: number) => string;
  domain?: [number, number]; label: string; dots?: Dots | Dots[]; yFmt?: (v: number) => string;
}) {
  const dotSets = dots === undefined ? [] : Array.isArray(dots) ? dots : [dots];
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const dates = series[0]?.points.map(p => p.date) ?? [];
  const all = [...series.flatMap(s => s.points), ...dotSets.flatMap(d => d.points)].map(p => p.value).filter((v): v is number => v !== null);
  const lo0 = domain ? domain[0] : all.length ? Math.min(...all) : 0;
  const hi0 = domain ? domain[1] : all.length ? Math.max(...all) : 1;
  const padv = domain ? 0 : Math.max((hi0 - lo0) * 0.15, Math.abs(hi0) * 0.01, 0.5);
  const yt = ticks(lo0 - padv, hi0 + padv);
  const lo = yt[0], hi = yt[yt.length - 1];
  const inner = Math.max(1, width - PAD.left - PAD.right);
  const x = (i: number) => PAD.left + (dates.length <= 1 ? inner / 2 : inner * i / (dates.length - 1));
  const y = (v: number) => PAD.top + (H - PAD.top - PAD.bottom) * (1 - (v - lo) / (hi - lo || 1));
  const path = (pts: Point[], connect = false) => {
    let d = '', pen = false;
    pts.forEach((p, i) => {
      if (p.value === null) { if (!connect) pen = false; return; }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const onMove = (e: React.PointerEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const px = e.clientX - r.left;
    if (dates.length === 0) return;
    const i = Math.round((px - PAD.left) / (inner / Math.max(1, dates.length - 1)));
    setHover(Math.max(0, Math.min(dates.length - 1, i)));
  };
  return (
    <div ref={ref} className="relative touch-pan-y" onPointerMove={onMove} onPointerDown={onMove} onPointerLeave={() => setHover(null)}
      tabIndex={0} aria-label={label}
      onKeyDown={e => {
        if (e.key === 'ArrowRight') setHover(h => Math.min(dates.length - 1, (h ?? -1) + 1));
        if (e.key === 'ArrowLeft') setHover(h => Math.max(0, (h ?? dates.length) - 1));
      }} onBlur={() => setHover(null)}>
      {width > 0 && (
        <svg width={width} height={H} role="img" aria-label={label}>
          <YAxis values={yt} y={y} width={width} fmt={yFmt ?? compact} />
          {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={H - PAD.bottom} stroke="#525252" strokeWidth={1} />}
          {dotSets.map((d, k) => d.points.map((p, i) => p.value === null ? null : (
            <circle key={`${k}-${p.date}`} cx={x(i)} cy={y(p.value)} r={d.r ?? 3} fill={d.color} opacity={d.opacity ?? 0.55}
              stroke={d.r ? SURFACE : undefined} strokeWidth={d.r ? 2 : undefined} />
          )))}
          {series.map(s => (
            <path key={s.name} d={path(s.points, s.connect)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {series.map(s => {
            const last = [...s.points.keys()].reverse().find(i => s.points[i].value !== null);
            return last === undefined ? null : (
              <circle key={s.name} cx={x(last)} cy={y(s.points[last].value!)} r={4} fill={s.color} stroke={SURFACE} strokeWidth={2} />
            );
          })}
          {hover !== null && series.map(s => s.points[hover]?.value == null ? null : (
            <circle key={s.name} cx={x(hover)} cy={y(s.points[hover].value!)} r={4} fill={s.color} stroke={SURFACE} strokeWidth={2} />
          ))}
          {xLabels(dates, x, width)}
        </svg>
      )}
      {hover !== null && dates[hover] && (
        <Tooltip x={x(hover)} width={width}>
          {dotSets.map((d, k) => (d.name && d.points[hover]?.value == null) ? null : (
            <div key={k} className="flex items-center justify-between gap-2">
              <span className="font-semibold text-neutral-100">{d.points[hover]?.value == null ? '–' : fmt(d.points[hover].value!)}</span>
              <span className="inline-flex items-center gap-1 text-neutral-500 truncate">
                {d.name && <span className="size-2 rounded-full shrink-0" style={{ background: d.color }} />}{d.name ?? 'that day'}
              </span>
            </div>
          ))}
          {series.map(s => (
            <div key={s.name} className="flex items-center justify-between gap-2">
              <span className="font-semibold text-neutral-100">{s.points[hover]?.value == null ? '–' : fmt(s.points[hover].value!)}</span>
              <span className="inline-flex items-center gap-1 text-neutral-500 truncate">
                <span className="h-0.5 w-2.5 rounded shrink-0" style={{ background: s.color }} />{s.name}
              </span>
            </div>
          ))}
          <div className="text-neutral-500 mt-0.5">{shortDate(dates[hover])}</div>
        </Tooltip>
      )}
    </div>
  );
}

/** A 30-day trend for a stat tile: one muted line, the latest point in the accent. */
export function Sparkline({ values, label }: { values: (number | null)[]; label: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const h = 36;
  const nums = values.filter((v): v is number => v !== null);
  if (nums.length < 2) return <div ref={ref} className="h-9" />;
  const lo = Math.min(...nums), hi = Math.max(...nums);
  const x = (i: number) => 4 + (width - 8) * i / (values.length - 1);
  const y = (v: number) => 4 + (h - 8) * (1 - (v - lo) / (hi - lo || 1));
  let d = '', pen = false, last = -1;
  values.forEach((v, i) => {
    if (v === null) { pen = false; return; }
    d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true; last = i;
  });
  return (
    <div ref={ref} className="h-9">
      {width > 0 && (
        <svg width={width} height={h} role="img" aria-label={label}>
          <path d={d} fill="none" stroke="#737373" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          <circle cx={x(last)} cy={y(values[last]!)} r={4} fill={SERIES[0]} stroke={SURFACE} strokeWidth={2} />
        </svg>
      )}
    </div>
  );
}


