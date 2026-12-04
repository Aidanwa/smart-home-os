import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { ChevronLeft, ChevronRight, EyeOff, Lock } from 'lucide-react';
import { addDays, card, dayLabel, getJSON, healthChanged, type JournalDay } from './api';

const words = (t: string) => (t.trim() ? t.trim().split(/\s+/).length : 0);

/** One page per day, saved as you type. The text is encrypted on the hub and only shown here. */
export function JournalView({ today, day, goal, go }: { today: string; day: string; goal: number; go: (p: string) => void }) {
  const [text, setText] = useState('');
  const [loadedDay, setLoadedDay] = useState<string | null>(null);
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [days, setDays] = useState<JournalDay[]>([]);
  // A page with writing on it opens blurred, like the photos, so opening the tab in public shows
  // nothing; a tap shows it. It blurs again when you leave the app.
  const [shownDay, setShownDay] = useState<string | null>(null);
  const saved = useRef('');
  const timer = useRef<number | null>(null);
  const textRef = useRef('');
  const loadedDayRef = useRef<string | null>(null);
  useEffect(() => { textRef.current = text; loadedDayRef.current = loadedDay; }, [text, loadedDay]);

  const save = useCallback(async (d: string, t: string, keepalive = false) => {
    if (t === saved.current) return;
    setState('saving');
    try {
      const res = await fetch(`/api/health/journal/${d}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: t }), keepalive,
      });
      if (!res.ok) throw new Error(String(res.status));
      const current = loadedDayRef.current === d;  // a save for the page you just left mustn't overwrite this one
      const before = current ? words(saved.current) : goal;
      if (current) { saved.current = t; setState('saved'); }
      if (before < goal && words(t) >= goal && d === today) toast.success(`${goal} words: journal done for today`);
      healthChanged();
      setDays(ds => [{ date: d, words: words(t), updated_at: new Date().toISOString() }, ...ds.filter(x => x.date !== d)].filter(x => x.words > 0));
    } catch {
      setState('error');
    }
  }, [goal, today]);

  // Load the day's page (saving anything unsaved from the previous one first).
  useEffect(() => {
    let alive = true;
    (async () => {
      const res = await fetch(`/api/health/journal/${day}`);
      const body = res.ok ? await res.json() : null;
      if (!alive) return;
      if (!res.ok && res.status !== 404) toast.error('Couldn’t load that day’s journal');
      saved.current = body?.text ?? '';
      setText(body?.text ?? '');
      setShownDay(body?.text ? null : day);
      setLoadedDay(day);
      setState('idle');
    })();
    return () => {
      alive = false;
      if (timer.current) window.clearTimeout(timer.current);
      if (textRef.current !== saved.current) void save(day, textRef.current, true);
    };
  }, [day, save]);

  useEffect(() => {
    let alive = true;
    (async () => {
      const ds = await getJSON<JournalDay[]>('/api/health/journal?days=400', 'load your journal days');
      if (alive && ds) setDays(ds);
    })();
    const flush = () => {
      if (document.visibilityState !== 'hidden') return;
      setShownDay(null);
      if (textRef.current !== saved.current && loadedDayRef.current) void save(loadedDayRef.current, textRef.current, true);
    };
    document.addEventListener('visibilitychange', flush);
    return () => { alive = false; document.removeEventListener('visibilitychange', flush); };
  }, [save]);

  const onType = (t: string) => {
    setText(t);
    setShownDay(day);
    setState('idle');
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void save(day, t), 1200);
  };

  const hidden = loadedDay === day && shownDay !== day && text.trim() !== '';
  const n = words(text);
  const pct = Math.min(100, (n / goal) * 100);
  const written = new Map(days.map(d => [d.date, d.words]));

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] items-start">
      <section className={card}>
        <div className="flex items-center justify-between gap-2">
          <button type="button" aria-label="Previous day" onClick={() => go(`journal/${addDays(day, -1)}`)}
            className="size-10 rounded-lg text-neutral-400 hover:bg-neutral-800 flex items-center justify-center"><ChevronLeft size={18} /></button>
          <div className="text-center min-w-0">
            <p className="text-sm font-medium text-neutral-100 truncate">{day === today ? 'Today' : dayLabel(day, 'long')}</p>
            <p className="text-xs text-neutral-500" aria-live="polite">
              {state === 'saving' ? 'Saving…' : state === 'saved' ? 'Saved' : state === 'error' ? 'Not saved: check your connection' : <span className="inline-flex items-center gap-1"><Lock size={11} /> Private, encrypted</span>}
            </p>
          </div>
          <button type="button" aria-label="Next day" disabled={day >= today} onClick={() => go(day >= addDays(today, -1) ? 'journal' : `journal/${addDays(day, 1)}`)}
            className="size-10 rounded-lg text-neutral-400 hover:bg-neutral-800 disabled:opacity-30 flex items-center justify-center"><ChevronRight size={18} /></button>
        </div>
        <div className="relative">
        <textarea
          value={text} onChange={e => onType(e.target.value)} disabled={loadedDay !== day}
          aria-hidden={hidden || undefined} tabIndex={hidden ? -1 : undefined}
          onBlur={() => { if (timer.current) window.clearTimeout(timer.current); void save(day, text); }}
          placeholder="Brain dump. Whatever’s on your mind…" aria-label={`Journal for ${dayLabel(day, 'long')}`}
          className={`mt-3 w-full min-h-[50dvh] resize-y bg-transparent text-[15px] leading-relaxed text-neutral-100 placeholder:text-neutral-600 focus:outline-none ${hidden ? 'blur-md select-none pointer-events-none' : ''}`}
        />
        {hidden && (
          <button type="button" onClick={() => setShownDay(day)}
            className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-sm text-neutral-300">
            <EyeOff size={20} aria-hidden /> Tap to show
          </button>
        )}
        </div>
        <div className="mt-2">
          <div className="flex justify-between text-xs text-neutral-500 tabular-nums">
            <span>{n.toLocaleString()} word{n === 1 ? '' : 's'}</span>
            <span>{n >= goal ? 'Goal reached' : `${goal - n} to go`}</span>
          </div>
          <div className="mt-1.5 h-1.5 rounded-full bg-blue-950" role="progressbar" aria-label="Words toward your goal"
            aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
            <div className={`h-full rounded-full ${n >= goal ? 'bg-emerald-500' : 'bg-blue-500'}`} style={{ width: `${pct}%` }} />
          </div>
        </div>
      </section>
      <MonthCalendar today={today} selected={day} written={written} goal={goal} go={go} />
    </div>
  );
}

function MonthCalendar({ today, selected, written, goal, go }: {
  today: string; selected: string; written: Map<string, number>; goal: number; go: (p: string) => void;
}) {
  const [month, setMonth] = useState(selected.slice(0, 7));
  const [y, m] = month.split('-').map(Number);
  const first = new Date(y, m - 1, 1);
  const lead = (first.getDay() + 6) % 7;
  const daysIn = new Date(y, m, 0).getDate();
  const cells: (string | null)[] = [...Array(lead).fill(null), ...Array.from({ length: daysIn }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`)];
  const shift = (n: number) => { const d = new Date(y, m - 1 + n, 1); setMonth(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`); };
  let streak = 0;
  for (let d = (written.get(today) ?? 0) >= goal ? today : addDays(today, -1); (written.get(d) ?? 0) >= goal; d = addDays(d, -1)) streak++;
  const inMonth = cells.filter((c): c is string => !!c && (written.get(c) ?? 0) > 0).length;
  return (
    <section className={card}>
      <div className="flex items-center justify-between">
        <button type="button" aria-label="Previous month" onClick={() => shift(-1)} className="size-9 rounded-lg text-neutral-400 hover:bg-neutral-800 flex items-center justify-center"><ChevronLeft size={16} /></button>
        <p className="text-sm text-neutral-200">{first.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</p>
        <button type="button" aria-label="Next month" disabled={month >= today.slice(0, 7)} onClick={() => shift(1)} className="size-9 rounded-lg text-neutral-400 hover:bg-neutral-800 disabled:opacity-30 flex items-center justify-center"><ChevronRight size={16} /></button>
      </div>
      <div className="mt-2 grid grid-cols-7 gap-1 text-center">
        {['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((d, i) => <span key={i} className="text-[11px] text-neutral-600">{d}</span>)}
        {cells.map((c, i) => {
          if (!c) return <span key={i} />;
          const w = written.get(c) ?? 0;
          const future = c > today;
          return (
            <button key={c} type="button" disabled={future} onClick={() => go(c === today ? 'journal' : `journal/${c}`)}
              aria-label={`${dayLabel(c, 'long')}: ${w ? `${w} words` : 'nothing written'}`} aria-current={c === selected ? 'date' : undefined}
              className={`relative aspect-square max-h-11 rounded-lg text-xs tabular-nums flex items-center justify-center disabled:opacity-30
                ${c === selected ? 'ring-1 ring-blue-400 text-white' : 'text-neutral-400 hover:bg-neutral-800'}`}>
              {Number(c.slice(8))}
              {w > 0 && <span className={`absolute bottom-1 size-1.5 rounded-full ${w >= goal ? 'bg-emerald-400' : 'bg-neutral-500'}`} />}
            </button>
          );
        })}
      </div>
      <p className="mt-3 text-xs text-neutral-500">
        {inMonth} day{inMonth === 1 ? '' : 's'} written this month{streak > 0 ? ` · ${streak}-day streak at ${goal}+ words` : ''}.
        <span className="ml-1 inline-flex items-center gap-1"><span className="size-1.5 rounded-full bg-emerald-400" /> goal met</span>
        <span className="ml-2 inline-flex items-center gap-1"><span className="size-1.5 rounded-full bg-neutral-500" /> some</span>
      </p>
    </section>
  );
}
