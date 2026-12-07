import { useEffect, useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Clock, Plus, Trash2 } from 'lucide-react';
import type { DeviceState } from '../../hooks/useDevices';
import type { GroupInfo } from '../../hooks/useGroups';
import type { PreviewResult } from '../../hooks/useRoutines';
import type { Action, AttributeMap, ConditionMode, LeafCondition, PersonOption, RoomOption, RoutineSpec, TempUnit, Trigger } from './types';
import { ACTION_LABEL, formatInTz, isOneTime, joinConditions, nextId, splitConditions } from './types';
import { ActionFields, type RoutineOption } from './ActionFields';
import { findInfo } from './fieldLogic';
import { miredRange } from '../../lib/colorTemp';
import { useLightCapsMap } from '../../lib/lightCaps';
import { NumberField } from './NumberField';
import { TriggerRow } from './TriggerFields';
import { ConditionRow } from './ConditionFields';
import { newAction, newCondition, newTrigger } from './fieldLogic';
import { card, iconBtn, input, label } from './styles';
import { toast } from 'sonner';
import { ConfirmDialog } from '../ui/dialog';
import { useHealthEnabled } from '../../lib/health';
import { useCalendarEnabled, useCalendars } from '../../lib/calendar';
import { useTodoEnabled } from '../../lib/todo';

interface Props {
  initial: RoutineSpec;
  isNew: boolean;
  devices: Record<string, DeviceState>;
  groups: GroupInfo[];
  attributes: AttributeMap;
  tempUnit: TempUnit;
  /** Rooms from the floor plan, for room triggers and conditions. */
  rooms: RoomOption[];
  /** People, for presence (home/away) triggers and conditions. */
  people: PersonOption[];
  householdVisible?: boolean;
  timezone: string;
  preview: (spec: RoutineSpec, routineId?: string) => Promise<{ result: PreviewResult | null; error: string | null }>;
  /** Other routines, for 'Run routine' actions (the one being edited is left out). */
  routineOptions: RoutineOption[];
  /** The routine being edited (undefined for a new one), so the preview can catch call loops. */
  routineId?: string;
  onSave: (spec: RoutineSpec) => Promise<string | null>;
  onDelete?: () => Promise<void>;
  onCancel: () => void;
  /** Told whenever the form starts or stops differing from what was saved. */
  onDirtyChange?: (dirty: boolean) => void;
}

const addBtn = 'flex items-center gap-1.5 px-3 min-h-11 rounded-lg text-sm bg-neutral-900 border border-neutral-800 text-neutral-300 hover:border-neutral-600';

export function RoutineEditor({ initial, isNew, devices, groups, attributes, tempUnit, rooms, people, householdVisible = true, timezone, preview, routineOptions, routineId, onSave, onDelete, onCancel, onDirtyChange }: Props) {
  const [spec, setSpec] = useState<RoutineSpec>(initial);
  // Snapshot once: the parent builds `initial` afresh on every render (and a new routine gets new ids).
  const [initialJson] = useState(() => JSON.stringify(initial));
  const dirty = JSON.stringify(spec) !== initialJson;
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [pv, setPv] = useState<{ result: PreviewResult | null; error: string | null }>({ result: null, error: null });

  // Controllable devices (anything reporting an on/off state), sorted by name.
  const caps = useLightCapsMap();
  const healthOn = useHealthEnabled();  // "My health" conditions only for people with health on
  const todoOn = useTodoEnabled() === true;  // "My to-do list" conditions only with the list on
  const calendarOn = useCalendarEnabled() === true;  // calendar triggers/conditions only with the calendar on
  const calendars = useCalendars();
  const deviceOptions = useMemo(
    () =>
      Object.entries(devices)
        .filter(([, d]) => typeof d.state === 'string')
        .map(([ieee, d]) => ({
          ieee, name: (d.friendly_name as string) || ieee,
          hasColorTemp: d.color_temp !== undefined, hasBrightness: d.brightness !== undefined,
          range: miredRange(findInfo(attributes, ieee, 'color_temp')),
          hasColor: !!caps[ieee]?.color, effects: caps[ieee]?.effects ?? [],
        }))
        .sort((a, b) => a.name.localeCompare(b.name)),
    [devices, attributes, caps],
  );

  // Live validation + next fire times, debounced. Only meaningful once there's a name and an action.
  const previewable = spec.name.trim().length > 0 && spec.actions.length > 0
    && !spec.actions.some(a => (a.type === 'spotify_play' && !a.uri) || (a.type === 'agent' && !a.prompt.trim()) || (a.type === 'notify' && !a.message.trim()) || (a.type === 'routine' && !a.routine));
  useEffect(() => {
    if (!previewable) return;
    const handle = setTimeout(() => preview(spec, routineId).then(setPv), 400);
    return () => clearTimeout(handle);
  }, [spec]); // eslint-disable-line react-hooks/exhaustive-deps

  const patch = (p: Partial<RoutineSpec>) => setSpec(s => ({ ...s, ...p }));
  const setAt = <T,>(list: T[], i: number, v: T) => list.map((x, j) => (j === i ? v : x));
  const without = <T,>(list: T[], i: number) => list.filter((_, j) => j !== i);
  const moveAction = (i: number, dir: -1 | 1) => {
    const next = [...spec.actions];
    [next[i], next[i + dir]] = [next[i + dir], next[i]];
    patch({ actions: next });
  };

  const addAction = (type: Action['type']) => {
    const light = deviceOptions.find(d => d.hasBrightness)?.ieee ?? null;
    const a = newAction(type, nextId('a', spec.actions), deviceOptions[0]?.ieee ?? '', light, groups[0]?.id ?? null);
    patch({ actions: [...spec.actions, a] });
  };
  const missingMusic = spec.actions.some(a => a.type === 'spotify_play' && !a.uri);
  const emptyPrompt = spec.actions.some(a => a.type === 'agent' && !a.prompt.trim());
  const emptyMessage = spec.actions.some(a => a.type === 'notify' && !a.message.trim());
  const noRoutinePicked = spec.actions.some(a => a.type === 'routine' && !a.routine);

  const oneTime = isOneTime(spec.triggers);

  const handleSave = async () => {
    setSaving(true);
    // The flag only applies to one-time routines; drop it if the triggers no longer are.
    const err = await onSave(oneTime ? spec : { ...spec, delete_when_done: false });
    setSaving(false);
    if (err) toast.error(`Couldn’t save ${spec.name.trim() || 'the routine'}`, { description: err, duration: 10000 });
  };

  const cond = splitConditions(spec.conditions);
  const setConditions = (mode: ConditionMode, leaves: LeafCondition[]) => patch({ conditions: joinConditions(mode, leaves) });

  const canSave = previewable && !saving;
  const ctx = { attributes, tempUnit, rooms, people, householdVisible, calendars };

  return (
    <div className="flex flex-col gap-6 pb-6">
      <div>
        <label className={label}>Name</label>
        <input className={input} value={spec.name} placeholder="e.g. Weekday wake-up" maxLength={100}
          onChange={e => patch({ name: e.target.value })} />
      </div>

      {/* WHEN */}
      <section className="space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-neutral-200">When</h3>
          {spec.triggers.length > 1 && <p className="text-xs text-neutral-500">Any one of these starts it.</p>}
        </div>
        {spec.triggers.map((t, i) => (
          <TriggerRow key={t.id} trigger={t} ctx={ctx}
            onChange={nt => patch({ triggers: setAt<Trigger>(spec.triggers, i, nt) })}
            onRemove={() => patch({ triggers: without(spec.triggers, i) })} />
        ))}
        {spec.triggers.length === 0 && (
          <p className="text-xs text-neutral-500">Nothing starts it automatically: it only runs when you press Run now.</p>
        )}
        {oneTime && (
          <label className="flex items-center gap-2 min-h-10 text-sm text-neutral-300">
            <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={spec.delete_when_done}
              onChange={e => patch({ delete_when_done: e.target.checked })} />
            Delete when done
            <span className="text-xs text-neutral-500">(kept if it fails)</span>
          </label>
        )}
        <div className="flex flex-wrap gap-2">
          {([['time', 'Time'], ['sun', 'Sunrise/sunset'], ['room', 'Room occupied/empty'], ['presence', 'Arrive / leave home'], ['device', 'Device or sensor'],
            ...(calendarOn ? [['calendar', 'Calendar event']] as const : [])] as const).map(([type, text]) => (
            <button key={type} type="button" className={addBtn}
              onClick={() => patch({ triggers: [...spec.triggers, newTrigger(type, nextId('t', spec.triggers), attributes, rooms)] })}>
              <Plus size={14} /> {text}
            </button>
          ))}
        </div>
      </section>

      {/* ONLY IF */}
      <section className="space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-neutral-200">Only if</h3>
            <p className="text-xs text-neutral-500">
              {cond.leaves.length === 0 ? 'Optional. Checked each time it starts (Run now skips them).'
                : cond.leaves.length === 1 ? 'This must be true when it starts.'
                : cond.mode === 'any' ? 'At least one of these must be true when it starts.'
                : 'All of these must be true when it starts.'}
            </p>
          </div>
          {cond.editable && cond.leaves.length > 1 && (
            <div className="flex bg-neutral-900/50 p-1 rounded-xl border border-neutral-800 shrink-0" role="group" aria-label="Match all or any">
              {([['all', 'All'], ['any', 'Any']] as const).map(([m, text]) => (
                <button key={m} type="button" onClick={() => setConditions(m, cond.leaves)}
                  className={`px-4 min-h-9 rounded-lg text-sm font-medium ${cond.mode === m ? 'bg-neutral-700 text-white' : 'text-neutral-500'}`}>{text}</button>
              ))}
            </div>
          )}
        </div>
        {!cond.editable && (
          <p className="text-xs text-amber-400">These conditions were set up outside the editor (nested groups) and are kept as they are.</p>
        )}
        {cond.leaves.map((c, i) => (
          <div key={i} className="space-y-3">
            {i > 0 && <p className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500 text-center">{cond.mode === 'any' ? 'or' : 'and'}</p>}
            <ConditionRow condition={c} attributes={attributes} tempUnit={tempUnit} rooms={rooms} people={people} householdVisible={householdVisible} calendars={calendars}
              onChange={nc => setConditions(cond.mode, setAt<LeafCondition>(cond.leaves, i, nc))}
              onRemove={() => setConditions(cond.mode, without(cond.leaves, i))} />
          </div>
        ))}
        {cond.editable && <div className="flex flex-wrap gap-2">
          {([['time_window', 'Between times'], ['days', 'Days'], ['sun', 'Dark / light'], ['room', 'Room'], ['presence', 'Home / away'], ['device', 'Device reading'],
            ['holiday', 'Public holiday'], ...(todoOn ? [['todo', 'My to-do list']] as const : []),
            ...(calendarOn ? [['calendar', 'My calendar']] as const : []),
            ...(healthOn ? [['health', 'My health']] as const : [])] as const).map(([type, text]) => (
            <button key={type} type="button" className={addBtn}
              onClick={() => setConditions(cond.mode, [...cond.leaves, newCondition(type, attributes, rooms)])}>
              <Plus size={14} /> {text}
            </button>
          ))}
        </div>}
      </section>

      {/* DO */}
      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-neutral-200">Do</h3>
        {spec.actions.map((a, i) => (
          <div key={a.id} className={card}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs uppercase tracking-wider text-neutral-500">
                {i + 1}. {ACTION_LABEL[a.type]}
              </span>
              <div className="flex items-center gap-1">
                <button type="button" className={iconBtn} disabled={i === 0} onClick={() => moveAction(i, -1)} aria-label="Move up"><ArrowUp size={16} /></button>
                <button type="button" className={iconBtn} disabled={i === spec.actions.length - 1} onClick={() => moveAction(i, 1)} aria-label="Move down"><ArrowDown size={16} /></button>
                <button type="button" className={`${iconBtn} hover:text-red-400`} onClick={() => patch({ actions: without(spec.actions, i) })} aria-label="Remove"><Trash2 size={16} /></button>
              </div>
            </div>
            <ActionFields action={a} onChange={na => patch({ actions: setAt<Action>(spec.actions, i, na) })} deviceOptions={deviceOptions} groups={groups} routineOptions={routineOptions} attributes={attributes} rooms={rooms} />
          </div>
        ))}
        <div className="flex flex-wrap gap-2">
          {(['device', 'group', 'fade', 'delay', 'notify', 'routine', 'spotify_play', 'spotify_ctrl', 'agent'] as const).map(t => (
            <button key={t} type="button" onClick={() => addAction(t)} className={addBtn}>
              <Plus size={14} /> {ACTION_LABEL[t]}
            </button>
          ))}
        </div>
      </section>

      {/* ADVANCED */}
      <details>
        <summary className="text-sm text-neutral-400 cursor-pointer select-none min-h-11 flex items-center">Advanced</summary>
        <div className="mt-3 space-y-4">
          <div>
            <label className={label}>If it triggers while already running</label>
            <select className={input} value={spec.mode} onChange={e => patch({ mode: e.target.value as RoutineSpec['mode'] })}>
              <option value="single">Ignore the new trigger (single)</option>
              <option value="restart">Cancel and start over (restart)</option>
            </select>
            <p className="text-xs text-neutral-500 mt-1">Restart suits motion lights: each new trigger restarts the "wait, then off" timer.</p>
          </div>
          <div>
            <label className={label}>Catch-up window (minutes)</label>
            <NumberField integer min={0} max={1440} className={input} value={spec.grace_minutes}
              onChange={grace_minutes => patch({ grace_minutes })} />
            <p className="text-xs text-neutral-500 mt-1">If the hub was down at a scheduled time, still run when it's back, up to this late. Runs up to 30 seconds late always go ahead, even at 0.</p>
          </div>
        </div>
      </details>

      {/* PREVIEW */}
      <div className="rounded-xl border border-neutral-800 bg-neutral-900/50 p-3 text-xs space-y-1.5">
        {missingMusic ? (
          <p className="text-amber-400">Pick some music for the Play music action.</p>
        ) : emptyPrompt ? (
          <p className="text-amber-400">Write an instruction for the Ask the agent action.</p>
        ) : emptyMessage ? (
          <p className="text-amber-400">Write a message for the Notify action.</p>
        ) : noRoutinePicked ? (
          <p className="text-amber-400">Pick which routine the Run routine action starts.</p>
        ) : !previewable ? (
          <p className="text-neutral-500">Add a name and at least one action to see when it will run.</p>
        ) : pv.error ? (
          <p className="text-red-400 whitespace-pre-line">{pv.error}</p>
        ) : pv.result ? (
          <>
            <p className="text-neutral-400 flex items-center gap-1.5"><Clock size={13} />
              {pv.result.next_fires?.length
                ? <>Next: {pv.result.next_fires.slice(0, 3).map(f => formatInTz(f, timezone)).join(' · ')}</>
                : !spec.enabled ? 'Disabled: no scheduled runs'
                : spec.triggers.some(t => t.type === 'device') ? 'Runs when the device reading matches'
                : 'No scheduled runs'}
            </p>
            {(pv.result.warnings ?? []).map(w => <p key={w} className="text-amber-400">{w}</p>)}
          </>
        ) : (
          <p className="text-neutral-500">Checking…</p>
        )}
        <p className="text-neutral-600">Times are in {timezone}.</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!canSave} onClick={handleSave}
          className="flex-1 min-w-32 px-4 min-h-11 rounded-lg text-sm font-medium bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40">
          {saving ? 'Saving…' : isNew ? 'Create routine' : 'Save changes'}
        </button>
        <button type="button" onClick={onCancel} className="px-4 min-h-11 rounded-lg text-sm text-neutral-300 bg-neutral-900 border border-neutral-800">Cancel</button>
        {onDelete && (
          <button type="button" onClick={() => setConfirmDelete(true)}
            className="px-4 min-h-11 rounded-lg text-sm text-red-400 bg-red-500/10 border border-red-500/20">Delete</button>
        )}
      </div>
      {onDelete && (
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title={`Delete ${initial.name}?`}
          description="Its run history goes too. This can’t be undone."
          confirmLabel="Delete"
          busyLabel="Deleting…"
          destructive
          onConfirm={onDelete}
        />
      )}
    </div>
  );
}
