import { useEffect, useState } from 'react';
import { CalendarRange, ChevronRight, X } from 'lucide-react';
import { DISMISSED_KEY, recapCardTime, weekLabel, type Recap } from './recap';

/** The week's recap on Today, from Sunday 6 pm through Tuesday, until dismissed (per week, per device).
 *  Shows nothing for a week with nothing logged. */
export function RecapCard({ go }: { go: (path: string) => void }) {
  const [r, setR] = useState<Recap | null>(null);
  const [dismissed, setDismissed] = useState(() => localStorage.getItem(DISMISSED_KEY));
  const due = recapCardTime();

  useEffect(() => {
    if (!due) return;
    let alive = true;
    // Quiet: a failed load just leaves the card out.
    void fetch('/api/health/recap').then(res => (res.ok ? res.json() : null)).then((x: Recap | null) => { if (alive && x) setR(x); }).catch(() => {});
    return () => { alive = false; };
  }, [due]);

  if (!due || !r || !r.has_data || dismissed === r.week) return null;

  const dismiss = () => {
    localStorage.setItem(DISMISSED_KEY, r.week);
    setDismissed(r.week);
  };

  // One row: the headline is the news, the whole row opens the week.
  return (
    <section className="flex items-center rounded-2xl border border-violet-900/60 bg-violet-950/25">
      <button type="button" onClick={() => go(`recap/${r.week}`)}
        className="flex-1 min-w-0 flex items-center gap-3 pl-4 pr-1 py-2.5 text-left rounded-l-2xl hover:bg-violet-900/20">
        <CalendarRange size={18} className="text-violet-300 shrink-0" />
        <span className="min-w-0">
          <span className="block text-[11px] font-semibold uppercase tracking-wider text-violet-300">Your week · {weekLabel(r.week, r.end)}</span>
          <span className="block text-sm text-neutral-100 leading-snug line-clamp-2">{r.headline}</span>
        </span>
        <ChevronRight size={16} className="text-violet-300/70 shrink-0 ml-auto" />
      </button>
      <button type="button" aria-label="Dismiss the recap" onClick={dismiss}
        className="shrink-0 size-10 mr-1 flex items-center justify-center rounded-lg text-neutral-500 hover:text-white hover:bg-neutral-800/60"><X size={16} /></button>
    </section>
  );
}
