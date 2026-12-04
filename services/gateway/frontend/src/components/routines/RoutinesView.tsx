import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useCalendars } from '../../lib/calendar';
import { ArrowLeft, History, Plus, TrendingUp, Workflow } from 'lucide-react';
import { toast } from 'sonner';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import type { DeviceState } from '../../hooks/useDevices';
import { useGroups } from '../../hooks/useGroups';
import { useDeviceAttributes, useRoutines } from '../../hooks/useRoutines';
import { RoutineEditor } from './RoutineEditor';
import { RunHistory } from './RunHistory';
import { RoutineList } from './RoutineList';
import { RoutineActivity } from './RoutineActivity';
import { CurvesView } from './curves/CurvesView';
import type { Curve } from './curves/types';
import type { PersonOption, RoomOption, Routine, RoutineSpec, TempUnit } from './types';
import { usePresence } from '../../hooks/usePresence';
import { useRoomIndex } from '../../hooks/useRoomIndex';
import { isPresenceSensor } from '../../lib/deviceUtils';
import { useTempUnit } from '../../lib/tempUnit';
import { emptyRoutine } from './types';
import { ConfirmDialog } from '../ui/dialog';

const sheetClass = 'bg-neutral-950 border-l-neutral-800 text-neutral-200 overflow-y-auto overflow-x-hidden data-[side=right]:w-full data-[side=right]:sm:max-w-lg p-4 sm:p-6 gap-4';

type Panel = { kind: 'edit'; routine: Routine | null } | { kind: 'history'; routine: Routine } | null;

/** Links: #routines/activity, #routines/curves, #routines/history/<routine id> (notifications). */
type DeepLink = { kind: 'activity' } | { kind: 'curves' } | { kind: 'history'; id: string } | null;
function parseDeepLink(): DeepLink {
  const m = window.location.hash.match(/^#routines\/(activity|curves|history\/([\w-]+))$/);
  if (!m) return null;
  if (m[2]) return { kind: 'history', id: m[2] };
  return m[1] === 'curves' ? { kind: 'curves' } : { kind: 'activity' };
}

function toSpec(r: Routine): RoutineSpec {
  const { name, description, enabled, mode, grace_minutes, delete_when_done, triggers, conditions, actions } = r;
  return { name, description, enabled, mode, grace_minutes, delete_when_done, triggers, conditions, actions };
}

export function RoutinesView({ devices }: { devices: Record<string, DeviceState> }) {
  const { routines, timezone, schedulerActive, loading, error, save, remove, setEnabled, runNow, duplicate, setReviewed, fetchRuns, preview } = useRoutines();
  const [view, setView] = useState<'list' | 'activity' | 'curves'>('list');
  const [editingCurve, setEditingCurve] = useState<Curve | 'new' | null>(null);
  const { groups } = useGroups();
  const attributes = useDeviceAttributes();
  const tempUnit: TempUnit = useTempUnit();  // shown/entered in the user's unit, stored as °C (Z2M native)
  // Rooms for room triggers/conditions and their summaries; hasSensor from what's placed in each.
  const roomIndex = useRoomIndex(true);
  const rooms = useMemo((): RoomOption[] => (roomIndex?.rooms ?? []).map(r => ({
    id: r.id, name: r.name,
    hasSensor: Object.entries(devices).some(([ieee, st]) => roomIndex?.roomOf[ieee] === r.id && isPresenceSensor(st)),
  })), [roomIndex, devices]);
  // People for presence triggers/conditions; reports: their phone sends home/away.
  const { data: presence } = usePresence();
  const people = useMemo((): PersonOption[] => (presence?.people ?? []).map(p => ({ id: p.user_id, name: p.username, reports: p.home !== null })), [presence]);
  const householdVisible = presence?.household_visible !== false;
  const calendars = useCalendars();
  const ctx = useMemo(() => ({ attributes, tempUnit, rooms, people, householdVisible, calendars }), [attributes, tempUnit, rooms, people, householdVisible, calendars]);
  const [panel, setPanel] = useState<Panel>(null);
  // Delete from a card's menu. The routine stays set while the dialog animates closed.
  const [deleting, setDeleting] = useState<Routine | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deepLink, setDeepLink] = useState<DeepLink>(parseDeepLink);
  useEffect(() => {
    const onHash = () => setDeepLink(parseDeepLink());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  // Acting on the URL once the routines have loaded is the point of this effect.
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!deepLink || (deepLink.kind === 'history' && loading)) return;
    if (deepLink.kind === 'activity') setView('activity');
    else if (deepLink.kind === 'curves') setView('curves');
    else {
      const r = routines.find(x => x.id === deepLink.id);
      if (r) { setView('list'); setPanel({ kind: 'history', routine: r }); }
      else toast.error('That routine no longer exists');
    }
    setDeepLink(null);
    window.history.replaceState(null, '', '#routines');  // Back shouldn't reopen it
  }, [deepLink, loading, routines]);
  /* eslint-enable react-hooks/set-state-in-effect */
  // Closing the editor by swiping, tapping outside or Escape asks first if there are unsaved edits.
  // (Cancel, Save and Delete close it directly.)
  const editorDirty = useRef(false);
  const setEditorDirty = useCallback((d: boolean) => { editorDirty.current = d; }, []);
  const closePanel = () => { editorDirty.current = false; setPanel(null); };
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const requestClose = () => {
    if (editorDirty.current) setConfirmDiscard(true);
    else closePanel();
  };
  const handleRun = async (r: Routine) => {
    const err = await runNow(r.id);
    if (err) toast.error(`Couldn’t run ${r.name}`, { description: err });
    else toast.success(`Started ${r.name}`);
  };

  const handleDuplicate = async (r: Routine) => {
    const { routine, error: err } = await duplicate(r.id);
    if (routine) setPanel({ kind: 'edit', routine });  // the copy starts disabled; open it to adjust
    else toast.error(`Couldn’t duplicate ${r.name}`, { description: err ?? undefined });
  };

  const handleReviewed = async (r: Routine) => {
    const err = await setReviewed(r.id, true);
    if (err) toast.error(`Couldn’t mark ${r.name} as reviewed`, { description: err });
    else toast.success(`${r.name} marked as reviewed`, {
      description: 'It comes back here if a later run has a problem.',
      action: { label: 'Undo', onClick: () => { setReviewed(r.id, false); } },
    });
  };

  const openRoutine = (id: string) => {
    const r = routines.find(x => x.id === id);
    if (r) setPanel({ kind: 'edit', routine: r });
    else toast.error('That routine no longer exists');
  };

  const editing = panel?.kind === 'edit' ? panel.routine : null;

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6 md:p-10 animate-in fade-in duration-500">
      <header className="mb-6 flex items-center justify-between gap-4">
        {view === 'list' ? (
          <h1 className="text-2xl font-medium tracking-tight">Routines</h1>
        ) : (
          <div className="flex items-center gap-1 min-w-0 -ml-2">
            <button type="button" onClick={() => setView('list')} aria-label="Back to routines"
              className="size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900">
              <ArrowLeft size={20} />
            </button>
            <h1 className="text-2xl font-medium tracking-tight truncate">{view === 'curves' ? 'Day curves' : 'Activity'}</h1>
          </div>
        )}
        <div className="flex items-center gap-2 shrink-0">
        {view === 'list' && (
          <>
            {/* Icon-only on phones so the title and New still fit. */}
            <button type="button" onClick={() => setView('curves')} aria-label="Day curves"
              className="flex items-center gap-1.5 px-3 sm:px-4 py-2 rounded-lg text-sm font-medium bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-200 shrink-0">
              <TrendingUp size={16} /> <span className="hidden sm:inline">Curves</span>
            </button>
            <button type="button" onClick={() => setView('activity')} aria-label="Activity"
              className="flex items-center gap-1.5 px-3 sm:px-4 py-2 rounded-lg text-sm font-medium bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-200 shrink-0">
              <History size={16} /> <span className="hidden sm:inline">Activity</span>
            </button>
          </>
        )}
        {view !== 'activity' && (
        <button type="button" onClick={() => (view === 'curves' ? setEditingCurve('new') : setPanel({ kind: 'edit', routine: null }))}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium bg-blue-600 hover:bg-blue-500 text-white shrink-0">
          <Plus size={16} /> New
        </button>
        )}
        </div>
      </header>

      {!schedulerActive && (
        <div className="mb-4 p-3 text-xs bg-amber-950/40 border border-amber-900 text-amber-300 rounded-lg">
          The scheduler isn't running on this gateway, so routines won't fire. Check the gateway logs.
        </div>
      )}
      {error && <div className="mb-4 p-3 text-xs bg-red-950/50 border border-red-900 text-red-400 rounded-lg">{error}</div>}

      {loading ? (
        <div className="space-y-2" aria-busy="true" aria-label="Loading routines">
          {[0, 1, 2, 3].map(i => <div key={i} className="h-20 rounded-xl bg-neutral-900/60 border border-neutral-800/60 animate-pulse" />)}
        </div>
      ) : view === 'activity' ? (
        <RoutineActivity timezone={timezone} onOpenRoutine={openRoutine} />
      ) : view === 'curves' ? (
        <CurvesView devices={devices} timezone={timezone} editing={editingCurve} setEditing={setEditingCurve} />
      ) : routines.length === 0 ? (
        <div className="py-20 text-center text-neutral-500">
          <Workflow className="mx-auto mb-4 opacity-50" size={48} />
          <h2 className="text-lg font-medium text-neutral-300">No routines yet</h2>
          <p className="text-xs mt-1 max-w-xs mx-auto leading-relaxed">Make lights and plugs change on their own: on a schedule, at sunset, or when a sensor or button reports something.</p>
        </div>
      ) : (
        <RoutineList routines={routines} timezone={timezone} groups={groups} ctx={ctx}
          onOpen={r => setPanel({ kind: 'edit', routine: r })}
          onHistory={r => setPanel({ kind: 'history', routine: r })}
          onRun={handleRun}
          onDuplicate={handleDuplicate}
          onReviewed={handleReviewed}
          onDelete={r => { setDeleting(r); setConfirmDelete(true); }}
          onToggle={async r => {
            const err = await setEnabled(r.id, !r.enabled);
            if (err) toast.error(`Couldn’t turn ${r.enabled ? 'off' : 'on'} ${r.name}`, { description: err });
          }} />
      )}

      <Sheet open={panel !== null} onOpenChange={open => !open && requestClose()}>
        <SheetContent className={sheetClass}>
          {panel?.kind === 'edit' && (
            <>
              <SheetHeader className="text-left p-0 pr-8">
                <SheetTitle className="text-neutral-100">{editing ? 'Edit routine' : 'New routine'}</SheetTitle>
                <SheetDescription className="text-xs text-neutral-500">{editing ? `Created by ${editing.owner_username ?? 'unknown'}` : 'Runs on the hub, even when no one has the app open.'}</SheetDescription>
              </SheetHeader>
              <RoutineEditor
                key={editing?.id ?? 'new'}
                initial={editing ? toSpec(editing) : emptyRoutine()}
                isNew={!editing}
                devices={devices}
                groups={groups}
                attributes={attributes}
                tempUnit={tempUnit}
                rooms={rooms}
                people={people}
                householdVisible={householdVisible}
                timezone={timezone}
                preview={preview}
                routineId={editing?.id}
                routineOptions={routines.filter(r => r.id !== editing?.id && !r.done).map(r => ({ id: r.id, name: r.name, enabled: r.enabled }))}
                onSave={async spec => {
                  const err = await save(spec, editing?.id);
                  if (!err) closePanel();
                  return err;
                }}
                onDelete={editing ? async () => {
                  const err = await remove(editing.id);
                  if (err) {
                    toast.error(`Couldn’t delete ${editing.name}`, { description: err });
                    throw new Error(err);  // keeps the confirm open
                  }
                  toast.success(`Deleted ${editing.name}`);
                  closePanel();
                } : undefined}
                onCancel={closePanel}
                onDirtyChange={setEditorDirty}
              />
            </>
          )}
          {panel?.kind === 'history' && (
            <>
              <SheetHeader className="text-left p-0 pr-8">
                <SheetTitle className="text-neutral-100">{panel.routine.name}</SheetTitle>
                <SheetDescription className="text-xs text-neutral-500">Recent runs, newest first. Tap a run to see each step.</SheetDescription>
              </SheetHeader>
              <RunHistory routineId={panel.routine.id} timezone={timezone} fetchRuns={fetchRuns} />
            </>
          )}
        </SheetContent>
      </Sheet>
      <ConfirmDialog
        open={confirmDiscard}
        onOpenChange={setConfirmDiscard}
        title="Discard your changes?"
        description="Your edits to this routine haven’t been saved."
        confirmLabel="Discard"
        cancelLabel="Keep editing"
        destructive
        onConfirm={closePanel}
      />
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${deleting?.name ?? 'routine'}?`}
        description="Its run history goes too. This can’t be undone."
        confirmLabel="Delete"
        busyLabel="Deleting…"
        destructive
        onConfirm={async () => {
          if (!deleting) return;
          const err = await remove(deleting.id);
          if (err) {
            toast.error(`Couldn’t delete ${deleting.name}`, { description: err });
            throw new Error(err);  // keeps the confirm open
          }
          toast.success(`Deleted ${deleting.name}`);
          // If its editor or history was open behind the dialog, close that too.
          if (panel?.routine?.id === deleting.id) setPanel(null);
        }}
      />
    </div>
  );
}
