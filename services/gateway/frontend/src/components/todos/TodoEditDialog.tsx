import { useState } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { ConfirmDialog } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';
import { fieldInput } from '../health/api';
import { deleteTodo, patchTodo, setFrog, type Todo, type TodoPatch } from './api';
import { TodoFields } from './TodoParts';

/** Change a to-do, make it today's frog, drop it or delete it. Keyed by the item, so it starts fresh. */
export function TodoEditDialog({ t, today, isFrog, onClose }: { t: Todo; today: string; isFrog: boolean; onClose: () => void }) {
  const [title, setTitle] = useState(t.title);
  const [notes, setNotes] = useState(t.notes);
  const [importance, setImportance] = useState(t.importance);
  const [effort, setEffort] = useState(t.effort);
  const [due, setDue] = useState(t.due_date);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const changes: TodoPatch = {};
  if (title.trim() !== t.title) changes.title = title.trim();
  if (notes.trim() !== t.notes) changes.notes = notes.trim();
  if (importance !== t.importance) changes.importance = importance;
  if (effort !== t.effort) changes.effort = effort;
  if (due !== t.due_date) changes.due_date = due;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    const ok = await fn();
    setBusy(false);
    if (ok) onClose();
  };

  const save = () => run(() => Object.keys(changes).length ? patchTodo(t.id, changes) : Promise.resolve(true));
  const open = t.status === 'open';

  return (
    <Dialog open onOpenChange={o => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogTitle>{open ? 'To-do' : t.status === 'done' ? 'Done' : 'Dropped'}</DialogTitle>
        <DialogDescription className="sr-only">Change this to-do</DialogDescription>
        <form className="mt-4 space-y-4" onSubmit={e => { e.preventDefault(); if (title.trim()) void save(); }}>
          <input className={fieldInput} value={title} maxLength={200} aria-label="Title" onChange={e => setTitle(e.target.value)} />
          <TodoFields today={today} importance={importance} effort={effort} due={due}
            onImportance={setImportance} onEffort={setEffort} onDue={setDue} />
          <div>
            <span className="block text-xs font-medium text-neutral-400 mb-1.5">Notes</span>
            <textarea className={`${fieldInput} min-h-20`} value={notes} maxLength={2000} aria-label="Notes" onChange={e => setNotes(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-2">
            {open && !isFrog && (t.importance === 'A' || t.importance === 'B' || t.importance === 'C') && (
              <button type="button" disabled={busy} className={dialogButton.cancel} onClick={() => run(() => setFrog(t.id, 'today'))}>🐸 Make today’s frog</button>
            )}
            {open ? (
              <button type="button" disabled={busy} className={dialogButton.cancel} onClick={() => run(() => patchTodo(t.id, { status: 'dropped' }, 'drop that to-do'))}>Drop it</button>
            ) : (
              <button type="button" disabled={busy} className={dialogButton.cancel} onClick={() => run(() => patchTodo(t.id, { status: 'open' }, 'reopen that to-do'))}>Reopen</button>
            )}
            <button type="button" disabled={busy} className={dialogButton.cancel} onClick={() => setConfirmDelete(true)}>Delete</button>
          </div>
          <div className="flex gap-2 pt-1">
            <button type="button" className={dialogButton.cancel} onClick={onClose}>Cancel</button>
            <button type="submit" disabled={busy || !title.trim()} className={dialogButton.primary}>Save</button>
          </div>
        </form>
        <ConfirmDialog open={confirmDelete} onOpenChange={setConfirmDelete} title="Delete this to-do?"
          description="It’s removed for good. Dropping it instead keeps it out of the way." confirmLabel="Delete" destructive
          onConfirm={async () => { const ok = await deleteTodo(t.id); if (!ok) return false; onClose(); }} />
      </DialogContent>
    </Dialog>
  );
}
