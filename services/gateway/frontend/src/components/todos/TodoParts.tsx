import { useState, type FormEvent, type ReactNode } from 'react';
import { Circle, CircleCheck, Plus, Sparkles, Smartphone } from 'lucide-react';
import { card, fieldInput } from '../health/api';
import { addTodo, chipClass, dueLabel, EFFORT, endOfWeek, IMPORTANCE, plusDays, type Effort, type Importance, type Todo } from './api';

const LETTER_COLOR: Record<Importance, string> = {
  A: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  B: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  C: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  D: 'bg-neutral-800 text-neutral-400 border-neutral-700',
  E: 'bg-neutral-900 text-neutral-500 border-neutral-800',
};

export function Letter({ importance }: { importance: Importance }) {
  const info = IMPORTANCE.find(i => i.key === importance);
  return (
    <span title={info?.text} aria-label={`Importance ${importance}: ${info?.text}`}
      className={`inline-flex size-6 shrink-0 items-center justify-center rounded-md border text-xs font-bold ${LETTER_COLOR[importance]}`}>
      {importance}
    </span>
  );
}

/** The small line under a title: when it's due, how hard it is, where it came from. */
export function Meta({ t, today }: { t: Todo; today: string }) {
  const parts: ReactNode[] = [];
  if (t.due_date) {
    parts.push(<span key="due" className={t.overdue ? 'text-red-400' : t.due_date === today ? 'text-amber-300' : ''}>
      {t.overdue ? `Overdue · ${dueLabel(t.due_date, today)}` : `Due ${dueLabel(t.due_date, today).toLowerCase()}`}
    </span>);
  }
  if (t.effort !== 'medium') parts.push(<span key="effort">{t.effort === 'hard' ? 'Hard' : 'Easy'}</span>);
  if (t.source !== 'app') {
    parts.push(<span key="src" className="inline-flex items-center gap-1">
      {t.source === 'assistant' ? <Sparkles size={11} /> : <Smartphone size={11} />}{t.source === 'assistant' ? 'Assistant' : 'Shortcut'}
    </span>);
  }
  if (!parts.length) return null;
  return <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-neutral-500">{parts.flatMap((p, i) => i ? [<span key={`dot${i}`} aria-hidden>·</span>, p] : [p])}</p>;
}

/** One to-do: tap the circle to tick it off, the rest to open it. */
export function TodoRow({ t, today, onOpen, onDone, onKeep, onDrop }: {
  t: Todo; today: string; onOpen: (t: Todo) => void; onDone: (t: Todo) => void;
  onKeep?: (t: Todo) => void; onDrop?: (t: Todo) => void;
}) {
  const done = t.status === 'done';
  return (
    <li className="flex items-start gap-1 py-1">
      <button type="button" aria-label={done ? `${t.title}: done` : `Tick off ${t.title}`} disabled={done} onClick={() => onDone(t)}
        className="size-11 shrink-0 -my-1 flex items-center justify-center rounded-lg text-neutral-500 hover:text-emerald-400 disabled:text-emerald-500">
        {done ? <CircleCheck size={22} /> : <Circle size={22} />}
      </button>
      <div className="flex-1 min-w-0">
        <button type="button" onClick={() => onOpen(t)} className="w-full min-h-9 py-1.5 flex items-start gap-2 text-left">
          <Letter importance={t.importance} />
          <span className="min-w-0 flex-1">
            <span className={`block text-sm break-words ${done ? 'text-neutral-500 line-through' : 'text-neutral-100'}`}>{t.title}</span>
            {!done && <Meta t={t} today={today} />}
          </span>
        </button>
        {t.stale && onKeep && onDrop && (
          <div className="mb-1 ml-8 flex flex-wrap items-center gap-2 text-xs text-neutral-400">
            <span>Untouched for a month. Still want this?</span>
            <button type="button" className={chipClass(false)} onClick={() => onKeep(t)}>Keep</button>
            <button type="button" className={chipClass(false)} onClick={() => onDrop(t)}>Drop it</button>
          </div>
        )}
      </div>
    </li>
  );
}

/** Importance, due date and effort chips, shared by Quick add and the edit dialog. */
export function TodoFields({ today, importance, effort, due, onImportance, onEffort, onDue }: {
  today: string; importance: Importance; effort: Effort; due: string | null;
  onImportance: (i: Importance) => void; onEffort: (e: Effort) => void; onDue: (d: string | null) => void;
}) {
  const presets: [string, string | null][] = [['No date', null], ['Today', today], ['Tomorrow', plusDays(today, 1)], ['This week', endOfWeek(today)]];
  const custom = due !== null && !presets.some(([, d]) => d === due);
  return (
    <div className="space-y-3">
      <div>
        <span className="block text-xs font-medium text-neutral-400 mb-1.5">How important?</span>
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Importance">
          {IMPORTANCE.map(i => (
            <button key={i.key} type="button" role="radio" aria-checked={importance === i.key} title={i.text}
              className={`${chipClass(importance === i.key)} min-w-11`} onClick={() => onImportance(i.key)}>{i.label}</button>
          ))}
        </div>
        <p className="mt-1 text-[11px] text-neutral-500">{IMPORTANCE.find(i => i.key === importance)?.text}</p>
      </div>
      <div>
        <span className="block text-xs font-medium text-neutral-400 mb-1.5">Due</span>
        <div className="flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label="Due">
          {presets.map(([label, d]) => (
            <button key={label} type="button" role="radio" aria-checked={!custom && due === d} className={chipClass(!custom && due === d)}
              onClick={() => onDue(d)}>{label}</button>
          ))}
          <input type="date" aria-label="Due date" value={due ?? ''} onChange={e => onDue(e.target.value || null)}
            className={`min-h-9 rounded-full border px-3 text-xs bg-neutral-950 [color-scheme:dark] ${custom ? 'border-neutral-100 text-neutral-100' : 'border-neutral-800 text-neutral-400'}`} />
        </div>
      </div>
      <div>
        <span className="block text-xs font-medium text-neutral-400 mb-1.5">How hard? (the hardest goes first among equals)</span>
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Effort">
          {EFFORT.map(e => (
            <button key={e.key} type="button" role="radio" aria-checked={effort === e.key} className={chipClass(effort === e.key)}
              onClick={() => onEffort(e.key)}>{e.label}</button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Type and press Enter; the chips (importance, date, effort) appear once there's text. */
export function QuickAdd({ today, placeholder = 'Add a to-do…' }: { today: string; placeholder?: string }) {
  const [title, setTitle] = useState('');
  const [importance, setImportance] = useState<Importance>('B');
  const [effort, setEffort] = useState<Effort>('medium');
  const [due, setDue] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim() || busy) return;
    setBusy(true);
    const res = await addTodo({ title: title.trim(), importance, effort, due_date: due });
    setBusy(false);
    if (res) {
      setTitle(''); setImportance('B'); setEffort('medium'); setDue(null);
    }
  };

  return (
    <form onSubmit={submit} className={card}>
      <div className="flex gap-2">
        <input className={fieldInput} value={title} maxLength={200} placeholder={placeholder} aria-label="New to-do"
          enterKeyHint="done" onChange={e => setTitle(e.target.value)} />
        <button type="submit" aria-label="Add" disabled={!title.trim() || busy}
          className="size-11 shrink-0 flex items-center justify-center rounded-lg bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-40">
          <Plus size={20} />
        </button>
      </div>
      {title.trim() && (
        <div className="mt-3 animate-in fade-in slide-in-from-top-1 duration-200">
          <TodoFields today={today} importance={importance} effort={effort} due={due}
            onImportance={setImportance} onEffort={setEffort} onDue={setDue} />
        </div>
      )}
    </form>
  );
}
