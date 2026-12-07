import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { muscleIndex, useMuscleTree } from './muscles';

const MAX = 10;  // per list (api/health_routes.ExerciseIn)

/** Which muscles an exercise works: each muscle or head is "Main" (primary), "Helps" (secondary) or
 *  neither. A muscle with heads means all of them; pick a head when the exercise favours it. */
export function MusclePicker({ primary, secondary, onChange }: {
  primary: string[]; secondary: string[]; onChange: (primary: string[], secondary: string[]) => void;
}) {
  const tree = useMuscleTree();
  const index = muscleIndex(tree);
  const [open, setOpen] = useState<string | null>(null);

  if (!tree) return <p className="text-xs text-neutral-500">Loading muscles…</p>;

  const role = (k: string) => (primary.includes(k) ? 'main' : secondary.includes(k) ? 'helps' : null);
  const set = (k: string, next: 'main' | 'helps') => {
    const p = primary.filter(x => x !== k), s = secondary.filter(x => x !== k);
    if (role(k) !== next) (next === 'main' ? p : s).push(k);
    if (p.length > MAX || s.length > MAX) return;
    onChange(p, s);
  };

  const row = (k: string, name: string, anatomy: string, head: boolean) => {
    const r = role(k);
    return (
      <li key={k} className={`flex items-center gap-2 py-1 ${head ? 'pl-4' : ''}`}>
        <div className="flex-1 min-w-0">
          <p className={`text-sm truncate ${head ? 'text-neutral-300' : 'text-neutral-100'}`}>{name}</p>
          {anatomy !== name && <p className="text-[11px] text-neutral-500 truncate">{anatomy}</p>}
        </div>
        <div className="flex rounded-lg bg-neutral-900 p-0.5 shrink-0" role="group" aria-label={name}>
          {(['main', 'helps'] as const).map(v => (
            <button key={v} type="button" aria-pressed={r === v} onClick={() => set(k, v)}
              className={`min-h-8 px-2.5 rounded-md text-xs ${r === v
                ? (v === 'main' ? 'bg-blue-600 text-white' : 'bg-neutral-600 text-white') : 'text-neutral-400 hover:text-neutral-200'}`}>
              {v === 'main' ? 'Main' : 'Helps'}
            </button>
          ))}
        </div>
      </li>
    );
  };

  const chip = (k: string, main: boolean) => (
    <span key={k} className={`text-xs rounded-full px-2 py-0.5 ${main ? 'bg-blue-600/25 text-blue-200' : 'bg-neutral-800 text-neutral-300'}`}>
      {index.get(k)?.name ?? k}
    </span>
  );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5 min-h-6">
        {primary.length + secondary.length === 0
          ? <span className="text-xs text-neutral-500">No muscles yet: this exercise won’t count on the Muscles page.</span>
          : [...primary.map(k => chip(k, true)), ...secondary.map(k => chip(k, false))]}
      </div>
      <ul className="rounded-xl border border-neutral-800 divide-y divide-neutral-800/70">
        {tree.map(g => {
          const keys = g.muscles.flatMap(m => [m.key, ...m.heads.map(h => h.key)]);
          const picked = keys.filter(k => role(k)).length;
          const isOpen = open === g.key;
          return (
            <li key={g.key}>
              <button type="button" onClick={() => setOpen(isOpen ? null : g.key)} aria-expanded={isOpen}
                className="w-full min-h-10 px-3 flex items-center justify-between gap-2 text-left">
                <span className="text-sm text-neutral-200">{g.name}</span>
                <span className="flex items-center gap-2 text-xs text-neutral-500">
                  {picked > 0 && <span className="text-blue-300">{picked} picked</span>}
                  <ChevronDown size={14} className={`transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                </span>
              </button>
              {isOpen && (
                <ul className="px-3 pb-2">
                  {g.muscles.flatMap(m => [row(m.key, m.name, m.anatomy, false), ...m.heads.map(h => row(h.key, h.name, h.anatomy, true))])}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
