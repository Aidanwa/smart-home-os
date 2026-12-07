import { useCallback, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { toast } from 'sonner';
import { ArrowLeft, Bell, ChevronDown, Moon } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { card, getJSON, primaryBtn, quietBtn, sectionTitle } from '../health/api';
import { Celebration } from '../health/Celebration';
import { HealthReminders } from '../health/HealthReminders';
import { patchTodo, setFrog, TODOS_CHANGED, type Todo, type TodoList } from './api';
import { Letter, Meta, QuickAdd, TodoRow } from './TodoParts';
import { TodoEditDialog } from './TodoEditDialog';

/** The To-do tab (docs/todos.md): today's frog first, then everything else ranked by importance,
 *  deadline and difficulty on the hub. Links: #todo, #todo/plan (pick tomorrow's frog), #todo/reminders. */

function subscribeHash(l: () => void) {
  window.addEventListener('hashchange', l);
  return () => window.removeEventListener('hashchange', l);
}
const readHash = () => window.location.hash.replace(/^#todo\/?/, '');

const REMINDER_HELP = '{todo:frog} is today’s frog, {todo:top3} the top three, {todo:due_today} what’s due or overdue, {todo:open} how many are open.';
const CELEBRATED_KEY = 'todo-frog-celebrated';

function useTodoList() {
  const [list, setList] = useState<TodoList | null>(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const l = await getJSON<TodoList>('/api/todos', 'load your to-do list');
      if (alive && l) setList(l);
    };
    void load();
    // Items added by the assistant or a Shortcut show up when you come back to the app.
    const onVisible = () => { if (document.visibilityState === 'visible') void load(); };
    window.addEventListener(TODOS_CHANGED, load);
    document.addEventListener('visibilitychange', onVisible);
    return () => { alive = false; window.removeEventListener(TODOS_CHANGED, load); document.removeEventListener('visibilitychange', onVisible); };
  }, []);
  return list;
}

export function TodoView() {
  const path = useSyncExternalStore(subscribeHash, readHash);
  const part = path.split('/')[0];
  const go = useCallback((p: string) => { window.location.hash = p ? `todo/${p}` : 'todo'; }, []);
  const list = useTodoList();
  const [editing, setEditing] = useState<Todo | null>(null);
  const [celebrate, setCelebrate] = useState(false);

  const inPlan = part === 'plan';
  const inReminders = part === 'reminders';
  const today = list?.day ?? '';

  const complete = async (t: Todo) => {
    const res = await patchTodo(t.id, { status: 'done' }, 'tick that off');
    if (!res) return;
    const wasFrog = list?.frog?.id === t.id;
    if (wasFrog && localStorage.getItem(CELEBRATED_KEY) !== today) {
      localStorage.setItem(CELEBRATED_KEY, today);
      setCelebrate(true);
    }
    toast.success(wasFrog ? 'Frog eaten' : 'Done', {
      description: t.title,
      action: { label: 'Undo', onClick: () => { void patchTodo(t.id, { status: 'open' }, 'undo that'); } },
    });
  };
  const keep = (t: Todo) => { void patchTodo(t.id, {}, 'keep that to-do'); };
  const drop = async (t: Todo) => {
    const res = await patchTodo(t.id, { status: 'dropped' }, 'drop that to-do');
    if (res) toast.success('Dropped', { description: t.title, action: { label: 'Undo', onClick: () => { void patchTodo(t.id, { status: 'open' }, 'undo that'); } } });
  };

  const iconBtn = 'size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900';

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6 md:p-10 animate-in fade-in duration-500">
      <div className="w-full max-w-2xl mx-auto">
        <header className="mb-4 flex items-center justify-between gap-3">
          {inPlan || inReminders ? (
            <div className="flex items-center gap-1 -ml-2 min-w-0">
              <button type="button" aria-label="Back" onClick={() => go('')} className={iconBtn}><ArrowLeft size={20} /></button>
              <h1 className="text-2xl font-medium tracking-tight truncate">{inPlan ? 'Plan tomorrow' : 'To-do reminders'}</h1>
            </div>
          ) : (
            <div className="flex items-center gap-3 min-w-0">
              <h1 className="text-2xl font-medium tracking-tight">To-do</h1>
              {!!list?.streak && (
                <span className="rounded-full border border-emerald-800/60 bg-emerald-950/40 px-2.5 py-1 text-xs text-emerald-300"
                  title="Days in a row you ate your frog">🐸 {list.streak}-day streak</span>
              )}
            </div>
          )}
          {!inPlan && !inReminders && (
            <div className="flex items-center">
              <button type="button" aria-label="Plan tomorrow" title="Plan tomorrow" onClick={() => go('plan')} className={iconBtn}><Moon size={20} /></button>
              <button type="button" aria-label="Reminders" title="Reminders" onClick={() => go('reminders')} className={iconBtn}><Bell size={20} /></button>
            </div>
          )}
        </header>

        {inReminders ? (
          <HealthReminders base="/api/todos/reminders" help={REMINDER_HELP} />
        ) : !list ? (
          <div className="space-y-3" aria-busy="true">
            <div className="h-16 rounded-2xl bg-neutral-900/60 animate-pulse" />
            <div className="h-32 rounded-2xl bg-neutral-900/60 animate-pulse" />
          </div>
        ) : inPlan ? (
          <PlanView list={list} onOpen={setEditing} />
        ) : (
          <div className="space-y-4">
            <QuickAdd today={today} />
            <FrogCard list={list} onDone={complete} onOpen={setEditing} />
            <MainList list={list} onOpen={setEditing} onDone={complete} onKeep={keep} onDrop={drop} />
          </div>
        )}
      </div>

      {editing && list && (
        <TodoEditDialog key={editing.id} t={editing} today={today} isFrog={list.frog?.id === editing.id} onClose={() => setEditing(null)} />
      )}
      <Celebration open={celebrate} onOpenChange={setCelebrate} emoji="🐸" title="Frog eaten"
        subtitle={list && list.streak > 1 ? `${list.streak} days in a row. The hardest part of today is done.` : 'The hardest part of today is done. Everything else is a bonus.'} />
    </div>
  );
}

function FrogCard({ list, onDone, onOpen }: { list: TodoList; onDone: (t: Todo) => void; onOpen: (t: Todo) => void }) {
  const [swap, setSwap] = useState(false);
  const frog = list.frog;
  const eaten = frog?.status === 'done';
  const choices = list.items;

  return (
    <section className="rounded-2xl border border-emerald-800/60 bg-emerald-950/25 p-4 sm:p-5">
      <h2 className={`${sectionTitle} !text-emerald-400/90`}>🐸 Today’s frog</h2>
      {!frog ? (
        <p className="mt-2 text-sm text-neutral-400">Nothing to eat. Add your most important task above.</p>
      ) : (
        <>
          <button type="button" onClick={() => onOpen(frog)} className="mt-2 w-full text-left flex items-start gap-2">
            <Letter importance={frog.importance} />
            <span className="min-w-0 flex-1">
              <span className={`block text-lg leading-snug break-words ${eaten ? 'text-neutral-500 line-through' : 'text-neutral-50'}`}>{frog.title}</span>
              {!eaten && <Meta t={frog} today={list.day} />}
            </span>
          </button>
          {eaten ? (
            <p className="mt-3 text-sm text-emerald-300">Eaten. Everything else today is a bonus.</p>
          ) : (
            <div className="mt-4 flex gap-2">
              <button type="button" className={`${primaryBtn} flex-1 !bg-emerald-600 hover:!bg-emerald-500`} onClick={() => onDone(frog)}>Eat it (done)</button>
              <button type="button" className={quietBtn} disabled={!choices.length} onClick={() => setSwap(true)}>Swap</button>
            </div>
          )}
        </>
      )}

      <Dialog open={swap} onOpenChange={setSwap}>
        <DialogContent>
          <DialogTitle>Swap today’s frog</DialogTitle>
          <DialogDescription>Pick the task that matters most today, usually the one you’d most like to put off.</DialogDescription>
          <ul className="mt-4 space-y-1.5">
            {choices.map(t => (
              <li key={t.id}>
                <button type="button" className="w-full min-h-12 rounded-xl border border-neutral-800 bg-neutral-950 px-3 py-2 text-left flex items-start gap-2 hover:bg-neutral-800/60"
                  onClick={async () => { const ok = await setFrog(t.id, 'today'); if (ok) setSwap(false); }}>
                  <Letter importance={t.importance} />
                  <span className="min-w-0 flex-1"><span className="block text-sm text-neutral-100 break-words">{t.title}</span><Meta t={t} today={list.day} /></span>
                </button>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </section>
  );
}

function MainList({ list, onOpen, onDone, onKeep, onDrop }: {
  list: TodoList; onOpen: (t: Todo) => void; onDone: (t: Todo) => void; onKeep: (t: Todo) => void; onDrop: (t: Todo) => void;
}) {
  const [showLater, setShowLater] = useState(false);
  const [showDone, setShowDone] = useState(false);
  const row = (t: Todo) => <TodoRow key={t.id} t={t} today={list.day} onOpen={onOpen} onDone={onDone} onKeep={onKeep} onDrop={onDrop} />;

  return (
    <>
      <section className={card}>
        <h2 className={sectionTitle}>Up next</h2>
        {list.items.length ? (
          <ul className="mt-2 divide-y divide-neutral-800/60">{list.items.map(row)}</ul>
        ) : (
          <p className="mt-2 text-sm text-neutral-500">{list.frog ? 'Nothing else. Eat the frog.' : 'Your list is empty.'}</p>
        )}
        <p className="mt-3 text-[11px] text-neutral-600">Ranked by importance (A–C), then deadline, then the harder one first.</p>
      </section>

      {!!list.later.length && (
        <Collapsible title={`Delegate or drop (${list.later.length})`} open={showLater} onToggle={() => setShowLater(v => !v)}>
          <ul className="mt-2 divide-y divide-neutral-800/60">{list.later.map(row)}</ul>
        </Collapsible>
      )}
      {!!list.done_today.length && (
        <Collapsible title={`Done today (${list.done_today.length})`} open={showDone} onToggle={() => setShowDone(v => !v)}>
          <ul className="mt-2 divide-y divide-neutral-800/60">{list.done_today.map(row)}</ul>
        </Collapsible>
      )}
    </>
  );
}

function Collapsible({ title, open, onToggle, children }: { title: string; open: boolean; onToggle: () => void; children: ReactNode }) {
  return (
    <section className={card}>
      <button type="button" aria-expanded={open} onClick={onToggle} className="w-full min-h-9 flex items-center justify-between text-left">
        <h2 className={sectionTitle}>{title}</h2>
        <ChevronDown size={16} className={`text-neutral-500 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && children}
    </section>
  );
}

/** Evening planning: pick tomorrow's frog tonight, so the morning starts with it. */
function PlanView({ list, onOpen }: { list: TodoList; onOpen: (t: Todo) => void }) {
  const picked = list.tomorrow_frog;
  const candidates = [...(list.frog && list.frog.status === 'open' ? [list.frog] : []), ...list.items].slice(0, 12);
  return (
    <div className="space-y-4">
      <p className="text-sm text-neutral-400">Decide tonight what you’ll do first tomorrow: the most important task, usually the one you’d most like to put off. Add anything that’s on your mind, too.</p>
      <section className="rounded-2xl border border-emerald-800/60 bg-emerald-950/25 p-4 sm:p-5">
        <h2 className={`${sectionTitle} !text-emerald-400/90`}>🐸 Tomorrow’s frog</h2>
        {picked ? (
          <button type="button" onClick={() => onOpen(picked)} className="mt-2 w-full text-left flex items-start gap-2">
            <Letter importance={picked.importance} />
            <span className="min-w-0 flex-1"><span className="block text-lg text-neutral-50 break-words">{picked.title}</span><Meta t={picked} today={list.day} /></span>
          </button>
        ) : <p className="mt-2 text-sm text-neutral-400">Not picked yet. Choose one below.</p>}
      </section>
      <QuickAdd today={list.day} placeholder="Something for tomorrow…" />
      <section className={card}>
        <h2 className={sectionTitle}>Your top tasks</h2>
        {candidates.length ? (
          <ul className="mt-2 divide-y divide-neutral-800/60">
            {candidates.map(t => (
              <li key={t.id} className="flex items-center gap-2 py-2">
                <button type="button" onClick={() => onOpen(t)} className="min-w-0 flex-1 min-h-9 flex items-start gap-2 text-left">
                  <Letter importance={t.importance} />
                  <span className="min-w-0 flex-1"><span className="block text-sm text-neutral-100 break-words">{t.title}</span><Meta t={t} today={list.day} /></span>
                </button>
                {picked?.id === t.id ? (
                  <span className="shrink-0 text-xs text-emerald-300 px-2">Tomorrow’s frog</span>
                ) : (
                  <button type="button" className={`${quietBtn} !min-h-9 !px-3 text-xs shrink-0`} onClick={() => { void setFrog(t.id, 'tomorrow'); }}>Pick 🐸</button>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="mt-2 text-sm text-neutral-500">Nothing open. Add tomorrow’s most important task above.</p>}
      </section>
    </div>
  );
}
