import { useEffect, useState } from 'react';
import { CalendarRange, X } from 'lucide-react';
import { quietBtn } from './api';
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

  return (
    <section className="relative rounded-2xl border border-violet-900/60 bg-violet-950/25 p-4 sm:p-5">
      <button type="button" aria-label="Dismiss the recap" onClick={dismiss}
        className="absolute top-2 right-2 size-10 flex items-center justify-center rounded-lg text-neutral-500 hover:text-white hover:bg-neutral-800/60"><X size={16} /></button>
      <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-violet-300">
        <CalendarRange size={14} /> Your week · {weekLabel(r.week, r.end)}
      </p>
      <p className="mt-2 pr-8 text-base text-neutral-100 leading-snug">{r.headline}</p>
      <button type="button" className={`${quietBtn} mt-3`} onClick={() => go(`recap/${r.week}`)}>See the week</button>
    </section>
  );
}
