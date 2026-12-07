// Types and calls for the To-do tab (api/todo_routes.py, todos/ on the hub; docs/todos.md).
import { send } from '../health/api';

export type Importance = 'A' | 'B' | 'C' | 'D' | 'E';
export type Effort = 'easy' | 'medium' | 'hard';

export interface Todo {
  id: string;
  title: string;
  notes: string;
  importance: Importance;
  effort: Effort;
  due_date: string | null;
  status: 'open' | 'done' | 'dropped';
  frog_day: string | null;
  source: 'app' | 'assistant' | 'shortcut';
  created_at: string | null;
  done_at: string | null;
  score: number;
  /** Why it's where it is: "A", "due today", "hard". */
  reasons: string[];
  /** A C/D item nobody touched for 30 days: ask "still want this?". */
  stale: boolean;
  overdue: boolean;
}

export interface TodoList {
  /** The home's day (a day runs 4 am to 4 am). */
  day: string;
  frog: Todo | null;
  tomorrow_frog: Todo | null;
  items: Todo[];
  later: Todo[];
  done_today: Todo[];
  streak: number;
  counts: { open: number; due_today: number; overdue: number };
}

export type TodoPatch = Partial<Pick<Todo, 'title' | 'notes' | 'importance' | 'effort' | 'due_date' | 'status'>>;

export const IMPORTANCE: { key: Importance; label: string; text: string }[] = [
  { key: 'A', label: 'A', text: 'Must do: serious consequences if not' },
  { key: 'B', label: 'B', text: 'Should do: mild consequences' },
  { key: 'C', label: 'C', text: 'Nice to do: no real consequences' },
  { key: 'D', label: 'D', text: 'Delegate: someone else could do it' },
  { key: 'E', label: 'E', text: 'Drop: probably not worth doing' },
];

export const EFFORT: { key: Effort; label: string }[] = [
  { key: 'easy', label: 'Easy' }, { key: 'medium', label: 'Medium' }, { key: 'hard', label: 'Hard' },
];

/** A pill-shaped choice chip (importance, due, effort). */
export const chipClass = (on: boolean) =>
  `min-h-9 px-3 rounded-full text-xs font-medium border transition-colors ${on
    ? 'bg-neutral-100 text-neutral-900 border-neutral-100' : 'bg-neutral-950 text-neutral-400 border-neutral-800 hover:text-neutral-200'}`;

export const TODOS_CHANGED = 'todos-changed';
export const todosChanged = () => window.dispatchEvent(new Event(TODOS_CHANGED));

export async function addTodo(body: { title: string; importance: Importance; effort: Effort; due_date: string | null; notes?: string }) {
  const res = await send<Todo>('POST', '/api/todos', body, 'add that to your list');
  if (res) todosChanged();
  return res;
}

export async function patchTodo(id: string, body: TodoPatch, what = 'save that to-do') {
  const res = await send<Todo>('PATCH', `/api/todos/${id}`, body, what);
  if (res) todosChanged();
  return res;
}

export async function setFrog(id: string, day: 'today' | 'tomorrow') {
  const res = await send<Todo>('PUT', '/api/todos/frog', { id, day }, day === 'today' ? 'make that today’s frog' : 'pick tomorrow’s frog');
  if (res) todosChanged();
  return res;
}

export async function deleteTodo(id: string) {
  const res = await send('DELETE', `/api/todos/${id}`, undefined, 'delete that to-do');
  if (res) todosChanged();
  return res;
}

/** "2026-12-09" plus n days, as a plain date. */
export function plusDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** The coming Friday (today if it's Friday; next week's on the weekend). */
export function endOfWeek(today: string): string {
  const dow = new Date(`${today}T12:00:00`).getDay();  // 0 Sun … 6 Sat
  return plusDays(today, dow <= 5 ? 5 - dow : 6);
}

/** "Wed 9 Dec" style, relative where it helps. */
export function dueLabel(due: string, today: string): string {
  if (due === today) return 'Today';
  if (due === plusDays(today, 1)) return 'Tomorrow';
  const d = new Date(`${due}T12:00:00`);
  const days = Math.round((d.getTime() - new Date(`${today}T12:00:00`).getTime()) / 86400000);
  if (days < 0) return days === -1 ? 'Yesterday' : `${-days} days ago`;
  return d.toLocaleDateString(undefined, days < 7 ? { weekday: 'long' } : { month: 'short', day: 'numeric' });
}
