import { useEffect, useRef, useState } from 'react';
import type { GroupInfo } from '../../hooks/useGroups';
import { searchMusic, useSpotifyDevices } from '../../hooks/useRoutines';
import type { Action, AttributeMap, MusicResult, RoomOption, SetPayload } from './types';
import { AGENT_RUNS_PER_HOUR } from './types';
import { type MiredRange, miredToWarmth, unionRange, warmthToMired } from '../../lib/colorTemp';
import { COLOR_SWATCHES, effectLabel, hsToHex, xyToHex } from '../../lib/lightCaps';
import { NumberField } from './NumberField';
import { chip, input, label } from './styles';
import { isReading } from './fieldLogic';
import { useCalendarEnabled } from '../../lib/calendar';
import { useTodoEnabled } from '../../lib/todo';

export interface ActionFieldsProps {
  action: Action;
  onChange: (a: Action) => void;
  deviceOptions: { ieee: string; name: string; hasColorTemp: boolean; hasBrightness: boolean; range: MiredRange; hasColor: boolean; effects: string[] }[];
  groups: GroupInfo[];
  /** Routines a 'run routine' action can start (the one being edited is left out). */
  routineOptions: RoutineOption[];
  /** For the notify action's "Insert value" picker. */
  attributes?: AttributeMap;
  rooms?: RoomOption[];
}

export interface RoutineOption { id: string; name: string; enabled: boolean }

/** A group's warmth scale spans all its members' ranges. */
function groupRange(group: GroupInfo | undefined, deviceOptions: ActionFieldsProps['deviceOptions']): MiredRange {
  const members = new Set(group?.members.map(m => m.ieee_address));
  return unionRange(deviceOptions.filter(d => d.hasColorTemp && members.has(d.ieee)).map(d => d.range));
}

export function ActionFields({ action, onChange, deviceOptions, groups, routineOptions, attributes = {}, rooms = [] }: ActionFieldsProps) {
  if (action.type === 'delay') return <DelayFields action={action} onChange={onChange} />;
  if (action.type === 'routine') return <RoutineCallFields action={action} onChange={onChange} options={routineOptions} />;
  if (action.type === 'spotify_play') return <MusicFields action={action} onChange={onChange} />;
  if (action.type === 'spotify_ctrl') return <MusicCtrlFields action={action} onChange={onChange} />;
  if (action.type === 'agent') return <AgentFields action={action} onChange={onChange} />;
  if (action.type === 'notify') return <NotifyFields action={action} onChange={onChange} attributes={attributes} rooms={rooms} />;
  if (action.type === 'fade') {
    const targets = [
      ...deviceOptions.filter(d => d.hasBrightness).map(d => ({ value: `d:${d.ieee}`, label: d.name, range: d.range })),
      ...groups.map(g => ({ value: `g:${g.id}`, label: `${g.friendly_name} (group)`, range: groupRange(g, deviceOptions) })),
    ];
    return <FadeFields action={action} onChange={onChange} targets={targets} />;
  }

  const selectedDevice = action.type === 'device' ? deviceOptions.find(d => d.ieee === action.device) : undefined;
  const groupMembers = action.type === 'group'
    ? new Set(groups.find(g => g.id === action.group)?.members.map(m => m.ieee_address)) : new Set<string>();
  // Brightness (and a transition, which is a fade) only for dimmable devices: not plugs like a heater.
  // A device that isn't reporting yet (missing) keeps every option.
  const dimmable = action.type === 'group'
    ? deviceOptions.some(d => d.hasBrightness && groupMembers.has(d.ieee))
    : !selectedDevice || selectedDevice.hasBrightness;
  const showColorTemp = action.type === 'group' || !!selectedDevice?.hasColorTemp;
  const range = action.type === 'device'
    ? selectedDevice?.range
    : groupRange(groups.find(g => g.id === action.group), deviceOptions);
  // Colour if the device (or any group member) can show one; effects for single devices only.
  const showColor = action.type === 'group'
    ? deviceOptions.some(d => d.hasColor && groupMembers.has(d.ieee))
    : !!selectedDevice?.hasColor;
  const effects = action.type === 'device' ? selectedDevice?.effects ?? [] : [];

  return (
    <>
      {action.type === 'device' ? (
        <select className={input} value={action.device} onChange={e => {
          // Switching to a device that can't dim drops the settings it can't use.
          const next = deviceOptions.find(d => d.ieee === e.target.value);
          const set = { ...action.set };
          if (next && !next.hasBrightness) { delete set.brightness; delete set.transition; }
          if (next && !next.hasColorTemp) delete set.color_temp;
          if (next && !next.hasColor) delete set.color;
          if (next && set.effect && !next.effects.includes(set.effect)) delete set.effect;
          onChange({ ...action, device: e.target.value, set: Object.keys(set).length ? set : { state: 'ON' } });
        }}>
          {!selectedDevice && <option value={action.device}>{action.device ? `Missing device (${action.device})` : 'Pick a device'}</option>}
          {deviceOptions.map(d => <option key={d.ieee} value={d.ieee}>{d.name}</option>)}
        </select>
      ) : (
        <select className={input} value={action.group} onChange={e => onChange({ ...action, group: parseInt(e.target.value) })}>
          {!groups.some(g => g.id === action.group) && <option value={action.group}>{groups.length ? `Missing group (${action.group})` : 'No groups exist'}</option>}
          {groups.map(g => <option key={g.id} value={g.id}>{g.friendly_name}</option>)}
        </select>
      )}
      <PayloadFields value={action.set} showBrightness={dimmable} showColorTemp={showColorTemp} range={range}
        showColor={showColor} effects={effects} onChange={set => onChange({ ...action, set })} />
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-500">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.stop_on_error} onChange={e => onChange({ ...action, stop_on_error: e.target.checked })} />
        Stop the routine if this fails
      </label>
    </>
  );
}

type DelayAction = Extract<Action, { type: 'delay' }>;

/** The unit is the user's choice, kept locally: deriving it from the value made "120 seconds"
 *  flip to "2 minutes" mid-typing. It starts as the largest unit that divides the value. */
function DelayFields({ action, onChange }: { action: DelayAction; onChange: (a: Action) => void }) {
  const [unit, setUnit] = useState(() => (action.seconds % 3600 === 0 ? 3600 : action.seconds % 60 === 0 ? 60 : 1));
  const maxInUnit = 43200 / unit;
  return (
    <div className="flex gap-2">
      <NumberField min={1 / unit} max={maxInUnit} className={input} value={Math.round((action.seconds / unit) * 100) / 100}
        onChange={n => onChange({ ...action, seconds: Math.max(1, Math.min(43200, Math.round(n * unit))) })} />
      <select className={`${input} w-32`} value={unit} onChange={e => {
        const next = parseInt(e.target.value);
        setUnit(next);
        // keep the number, change what it means: "5 minutes" -> "5 hours"
        onChange({ ...action, seconds: Math.max(1, Math.min(43200, Math.round((action.seconds / unit) * next))) });
      }}>
        <option value={1}>seconds</option>
        <option value={60}>minutes</option>
        <option value={3600}>hours</option>
      </select>
    </div>
  );
}

function PayloadFields({ value, onChange, showBrightness, showColorTemp, range, showColor, effects }: {
  value: SetPayload; onChange: (v: SetPayload) => void; showBrightness: boolean; showColorTemp: boolean; range?: MiredRange;
  showColor: boolean; effects: string[];
}) {
  const set = (k: keyof SetPayload, v: SetPayload[keyof SetPayload]) => {
    const next = { ...value, [k]: v };
    if (v === null || v === undefined) delete next[k];
    // A light shows a colour or a white, not both.
    if (k === 'color' && v != null) delete next.color_temp;
    if (k === 'color_temp' && v != null) delete next.color;
    onChange(next);
  };
  const pct = value.brightness != null ? Math.round((value.brightness / 254) * 100) : null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {([['ON', 'On'], ['OFF', 'Off'], ['TOGGLE', 'Toggle'], [null, 'Leave as is']] as const).map(([v, text]) => (
          <button key={text} type="button" className={chip((value.state ?? null) === v)} onClick={() => set('state', v)}>{text}</button>
        ))}
      </div>
      {/* Hidden for devices that can't dim, unless an older routine already sets it (so it can be unticked). */}
      {(showBrightness || pct != null) && (
        <OptionalNumber label="Brightness (%)" value={pct} min={1} max={100} defaultValue={100}
          unsupported={!showBrightness} onChange={v => set('brightness', v == null ? null : Math.round((v / 100) * 254))} />
      )}
      {showColorTemp && (
        <OptionalNumber label="Warmth (%, 0 coolest – 100 warmest)" min={0} max={100} defaultValue={75}
          value={value.color_temp != null && range ? miredToWarmth(value.color_temp, range) : null}
          onChange={v => set('color_temp', v == null || !range ? null : warmthToMired(v, range))} />
      )}
      {(showColor || value.color != null) && (
        <OptionalColor value={value.color ?? null} onChange={v => set('color', v)} />
      )}
      {(effects.length > 0 || value.effect != null) && (
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400 flex-1">
            <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={value.effect != null}
              onChange={e => set('effect', e.target.checked ? (effects.includes('blink') ? 'blink' : effects[0] ?? null) : null)} />
            Effect
          </label>
          {value.effect != null && (
            <select className={`${input} w-44`} value={value.effect} onChange={e => set('effect', e.target.value)}>
              {!effects.includes(value.effect) && <option value={value.effect}>{effectLabel(value.effect)} (not on this light)</option>}
              {effects.map(e => <option key={e} value={e}>{effectLabel(e)}</option>)}
            </select>
          )}
        </div>
      )}
      {(showBrightness || value.transition != null) && (
        <OptionalNumber label="Transition (seconds)" value={value.transition ?? null} min={0} max={3600} defaultValue={2}
          unsupported={!showBrightness} onChange={v => set('transition', v)} />
      )}
    </div>
  );
}

/** A colour for the step: swatches, or any colour from the picker. Stored as hex. */
function OptionalColor({ value, onChange }: { value: SetPayload['color']; onChange: (v: SetPayload['color']) => void }) {
  const hex = value?.hex ?? (value?.x != null && value?.y != null ? xyToHex(value.x, value.y)
    : value?.hue != null && value?.saturation != null ? hsToHex(value.hue, value.saturation) : null);
  return (
    <div>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={value != null}
          onChange={e => onChange(e.target.checked ? { hex: COLOR_SWATCHES[0].hex } : null)} />
        Colour (instead of warmth)
      </label>
      {value != null && (
        <div className="flex flex-wrap items-center gap-1.5 pl-7">
          {COLOR_SWATCHES.map(s => (
            <button key={s.hex} type="button" aria-label={s.name} title={s.name} onClick={() => onChange({ hex: s.hex })}
              className={`size-8 rounded-full border-2 ${hex?.toLowerCase() === s.hex ? 'border-white' : 'border-neutral-800'}`}
              style={{ background: s.hex }} />
          ))}
          <input type="color" aria-label="Any colour" value={hex ?? '#ffffff'} onChange={e => onChange({ hex: e.target.value })}
            className="h-8 w-12 rounded-lg border border-neutral-800 bg-neutral-950 cursor-pointer" />
        </div>
      )}
    </div>
  );
}

function OptionalNumber({ label: text, value, min, max, defaultValue, onChange, unsupported }: {
  label: string; value: number | null; min: number; max: number; defaultValue: number; onChange: (v: number | null) => void;
  unsupported?: boolean;  // set by an older routine on a device that can't use it
}) {
  return (
    <div>
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400 flex-1">
          <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={value != null} onChange={e => onChange(e.target.checked ? defaultValue : null)} />
          {text}
        </label>
        {value != null && (
          <NumberField min={min} max={max} className={`${input} w-24`} value={value} onChange={onChange} />
        )}
      </div>
      {unsupported && value != null && (
        <p className="text-xs text-amber-400/90">This device can’t dim, so this has no effect. Untick it to remove it.</p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ fade

type FadeAction = Extract<Action, { type: 'fade' }>;
export interface FadeTargetOption { value: string; label: string; range: MiredRange }  // "d:<ieee>" or "g:<id>"

export function FadeFields({ action, onChange, targets }: { action: FadeAction; onChange: (a: Action) => void; targets: FadeTargetOption[] }) {
  const current = action.device !== null ? `d:${action.device}` : `g:${action.group}`;
  const pct = (b: number) => Math.round((b / 254) * 100);
  const toBright = (p: number) => Math.round((p / 100) * 254);
  const range = targets.find(t => t.value === current)?.range ?? unionRange([]);
  const warm = (m: number) => miredToWarmth(m, range);
  const toMired = (p: number) => warmthToMired(p, range);
  const [unit, setUnit] = useState(() => (action.duration_s % 60 === 0 ? 60 : 1));

  return (
    <div className="space-y-3">
      <select className={input} value={current} onChange={e => {
        const kind = e.target.value.slice(0, 1);
        const id = e.target.value.slice(2);
        onChange({ ...action, device: kind === 'd' ? id : null, group: kind === 'g' ? parseInt(id) : null });
      }}>
        {!targets.some(t => t.value === current) && <option value={current}>Missing light ({current.slice(2)})</option>}
        {targets.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
      </select>

      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="block text-xs text-neutral-400 mb-1">To brightness (%)</label>
          <NumberField integer min={0} max={100} className={input} value={pct(action.to_brightness)}
            onChange={p => onChange({ ...action, to_brightness: toBright(p) })} />
          {action.to_brightness === 0 && <p className="text-xs text-neutral-500 mt-1">0 fades to off.</p>}
        </div>
        <div>
          <label className="block text-xs text-neutral-400 mb-1">Over</label>
          <div className="flex gap-2">
            <NumberField min={1 / unit} max={6000 / unit} className={input} value={Math.round((action.duration_s / unit) * 100) / 100}
              onChange={n => onChange({ ...action, duration_s: Math.max(1, Math.min(6000, Math.round(n * unit))) })} />
            <select className={`${input} w-24`} value={unit} onChange={e => {
              const next = parseInt(e.target.value);
              setUnit(next);
              onChange({ ...action, duration_s: Math.max(1, Math.min(6000, Math.round((action.duration_s / unit) * next))) });
            }}>
              <option value={1}>sec</option>
              <option value={60}>min</option>
            </select>
          </div>
        </div>
      </div>

      <OptionalNumber label="Start from brightness (%)" value={action.from_brightness !== null ? pct(action.from_brightness) : null}
        min={1} max={100} defaultValue={1}
        onChange={v => onChange({ ...action, from_brightness: v === null ? null : Math.max(1, toBright(v)) })} />
      <p className="text-xs text-neutral-600 -mt-2">Otherwise it starts where the light is now (or at 1% if it is off).</p>

      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.to_color_temp !== null}
          onChange={e => onChange({ ...action, to_color_temp: e.target.checked ? toMired(25) : null, from_color_temp: e.target.checked ? action.from_color_temp : null })} />
        Also fade the white tone
      </label>
      {action.to_color_temp !== null && (
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-xs text-neutral-400 mb-1">From warmth (%, optional)</label>
            <NumberField integer min={0} max={100} className={input}
              value={action.from_color_temp !== null ? warm(action.from_color_temp) : null}
              onChange={p => onChange({ ...action, from_color_temp: toMired(p) })} />
          </div>
          <div>
            <label className="block text-xs text-neutral-400 mb-1">To warmth (%)</label>
            <NumberField integer min={0} max={100} className={input} value={warm(action.to_color_temp)}
              onChange={p => onChange({ ...action, to_color_temp: toMired(p) })} />
          </div>
          <p className="col-span-2 text-xs text-neutral-600">0% is the light's coolest white, 100% its warmest (candle-like).</p>
        </div>
      )}

      <select className={input} value={action.method} onChange={e => onChange({ ...action, method: e.target.value as FadeAction['method'] })}>
        <option value="native">Smooth: the bulb does the fade (recommended)</option>
        <option value="stepped">Stepped: small steps; stops if someone changes the light</option>
      </select>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.wait} onChange={e => onChange({ ...action, wait: e.target.checked })} />
        Wait for the fade to finish before the next action
      </label>
    </div>
  );
}

// ------------------------------------------------------------------ Spotify

type PlayAction = Extract<Action, { type: 'spotify_play' }>;
type CtrlAction = Extract<Action, { type: 'spotify_ctrl' }>;

function SpeakerSelect({ value, onChange, allowAny }: { value: string | null; onChange: (v: string | null) => void; allowAny?: boolean }) {
  const { names, error, loading } = useSpotifyDevices();
  if (error && !names.length) {
    return (
      <div className="space-y-1">
        <input className={input} value={value ?? ''} placeholder="Speaker name" onChange={e => onChange(e.target.value || (allowAny ? null : ''))} />
        <p className="text-xs text-amber-400">Couldn't list speakers: {error}</p>
      </div>
    );
  }
  return (
    <select className={input} value={value ?? ''} onChange={e => onChange(e.target.value || null)}>
      {allowAny && <option value="">Whatever is playing</option>}
      {value && !names.includes(value) && <option value={value}>{loading ? value : `${value} (not available now)`}</option>}
      {names.map(n => <option key={n} value={n}>{n}</option>)}
    </select>
  );
}

function MusicPicker({ action, onChange }: { action: PlayAction; onChange: (a: Action) => void }) {
  const [picking, setPicking] = useState(!action.uri);
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<{ q: string; results: MusicResult[]; error: string | null } | null>(null);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) return;
    const handle = setTimeout(() => searchMusic(q).then(r => setFound({ q, ...r })), 400);
    return () => clearTimeout(handle);
  }, [query]);

  if (!picking && action.uri) {
    return (
      <div className="flex items-center justify-between gap-2 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2">
        <div className="min-w-0">
          <p className="text-sm text-neutral-200 truncate">{action.title ?? action.uri}</p>
          <p className="text-xs text-neutral-500 truncate">{action.uri.split(':')[1]}</p>
        </div>
        <button type="button" className="text-xs text-blue-400 shrink-0 min-h-10 px-2 -mr-2" onClick={() => setPicking(true)}>Change</button>
      </div>
    );
  }
  const shown = found && found.q === query.trim() ? found : null;
  return (
    <div className="space-y-2">
      <input className={input} value={query} placeholder="Search your playlists, albums, artists, songs" onChange={e => setQuery(e.target.value)} />
      {shown?.error && <p className="text-xs text-red-400">{shown.error}</p>}
      {shown && !shown.error && shown.results.length === 0 && <p className="text-xs text-neutral-500">Nothing found.</p>}
      {shown && shown.results.length > 0 && (
        <ul className="max-h-64 overflow-y-auto rounded-lg border border-neutral-800 divide-y divide-neutral-800">
          {shown.results.map(r => (
            <li key={r.uri}>
              <button type="button" className="w-full text-left px-3 py-3 hover:bg-neutral-800/60"
                onClick={() => { onChange({ ...action, uri: r.uri, title: r.name }); setPicking(false); setQuery(''); }}>
                <p className="text-sm text-neutral-200 truncate">{r.name}</p>
                <p className="text-xs text-neutral-500 truncate">{r.subtitle}</p>
              </button>
            </li>
          ))}
        </ul>
      )}
      {action.uri && <button type="button" className="text-xs text-neutral-500 min-h-10" onClick={() => setPicking(false)}>Keep {action.title ?? 'current choice'}</button>}
    </div>
  );
}

export function MusicFields({ action, onChange }: { action: PlayAction; onChange: (a: Action) => void }) {
  const ramping = action.ramp_to !== null;
  return (
    <div className="space-y-3">
      <MusicPicker action={action} onChange={onChange} />
      <div>
        <label className="block text-xs text-neutral-400 mb-1">On speaker</label>
        <SpeakerSelect value={action.speaker} onChange={v => onChange({ ...action, speaker: v ?? '' })} />
      </div>
      <OptionalNumber label="Volume (%)" value={action.volume} min={0} max={100} defaultValue={30}
        onChange={volume => onChange({ ...action, volume, ...(volume === null ? { ramp_to: null, ramp_s: null } : {}) })} />
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={ramping} onChange={e => onChange(e.target.checked
          ? { ...action, volume: action.volume ?? 10, ramp_to: 40, ramp_s: 600 }
          : { ...action, ramp_to: null, ramp_s: null })} />
        Then gradually change the volume
      </label>
      {ramping && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
          to
          <NumberField integer min={0} max={100} className={`${input} w-20`} value={action.ramp_to}
            onChange={ramp_to => onChange({ ...action, ramp_to })} />
          % over
          <NumberField min={0.5} max={120} className={`${input} w-20`} value={action.ramp_s !== null ? Math.round((action.ramp_s / 60) * 10) / 10 : null}
            onChange={m => onChange({ ...action, ramp_s: Math.max(30, Math.min(7200, Math.round(m * 60))) })} />
          minutes
          <p className="w-full text-neutral-600">Stops early if you change the volume yourself or playback stops.</p>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-xs text-neutral-400 mr-1">Shuffle</span>
        {([[null, 'Leave as is'], [true, 'On'], [false, 'Off']] as const).map(([v, text]) => (
          <button key={text} type="button" className={chip(action.shuffle === v)} onClick={() => onChange({ ...action, shuffle: v })}>{text}</button>
        ))}
      </div>
    </div>
  );
}

export function MusicCtrlFields({ action, onChange }: { action: CtrlAction; onChange: (a: Action) => void }) {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <select className={input} value={action.cmd} onChange={e => {
          const cmd = e.target.value as CtrlAction['cmd'];
          onChange({ ...action, cmd, volume: cmd === 'volume' ? action.volume ?? 30 : null });
        }}>
          <option value="pause">Pause</option>
          <option value="resume">Resume</option>
          <option value="next">Next track</option>
          <option value="previous">Previous track</option>
          <option value="volume">Set volume</option>
        </select>
        <SpeakerSelect value={action.speaker} allowAny onChange={speaker => onChange({ ...action, speaker })} />
      </div>
      {action.cmd === 'volume' && (
        <div className="flex items-center gap-2 text-xs text-neutral-400">
          <NumberField integer min={0} max={100} className={`${input} w-20`} value={action.volume} onChange={volume => onChange({ ...action, volume })} />
          %
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ ask the agent

type AgentAction = Extract<Action, { type: 'agent' }>;

export function AgentFields({ action, onChange }: { action: AgentAction; onChange: (a: Action) => void }) {
  return (
    <div className="space-y-2">
      <textarea className={`${input} min-h-24`} maxLength={1000} value={action.prompt}
        placeholder="e.g. Pick calm music that suits today's weather and play it on Bedroom Speakers."
        onChange={e => onChange({ ...action, prompt: e.target.value })} />
      <div>
        <p className="text-xs text-neutral-400 mb-1.5">Send its reply as a notification</p>
        <div className="flex flex-wrap gap-2">
          {([[null, 'No'], ['owner', 'To the owner'], ['everyone', 'To everyone']] as const).map(([to, text]) => (
            <button key={text} type="button" className={chip((action.notify ?? null) === to)} onClick={() => onChange({ ...action, notify: to })}>
              {text}
            </button>
          ))}
        </div>
        {action.notify && (
          <p className="text-xs text-neutral-500 mt-1.5">The agent is told its reply goes to a phone, so it keeps it short. Tapping the notification opens this routine’s history.</p>
        )}
      </div>
      <p className="text-xs text-amber-400/90">
        Uses the AI: costs tokens and can do things a little differently each time. Runs at most {AGENT_RUNS_PER_HOUR}× per hour for this routine;
        extra triggers skip this step. Its reply and everything it did show in History.
      </p>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-500">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.stop_on_error} onChange={e => onChange({ ...action, stop_on_error: e.target.checked })} />
        Stop the routine if this fails
      </label>
    </div>
  );
}

// ------------------------------------------------------------------ run another routine

type RoutineCallAction = Extract<Action, { type: 'routine' }>;

export function RoutineCallFields({ action, onChange, options }: { action: RoutineCallAction; onChange: (a: Action) => void; options: RoutineOption[] }) {
  const selected = options.find(o => o.id === action.routine);
  return (
    <div className="space-y-2">
      <select className={input} value={action.routine} onChange={e => onChange({ ...action, routine: e.target.value })}>
        {!selected && <option value={action.routine}>{action.routine ? 'Missing routine (deleted?)' : 'Pick a routine'}</option>}
        {options.map(o => <option key={o.id} value={o.id}>{o.name}{o.enabled ? '' : ' (off)'}</option>)}
      </select>
      {selected && !selected.enabled && <p className="text-xs text-amber-400">That routine is turned off, so it won’t run until you turn it back on.</p>}
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.wait} onChange={e => onChange({ ...action, wait: e.target.checked })} />
        Wait for it to finish before the next action
      </label>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-400">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.check_conditions} onChange={e => onChange({ ...action, check_conditions: e.target.checked })} />
        Only if its own conditions pass
      </label>
      <p className="text-xs text-neutral-500">
        It runs as its own routine and shows in its own history. {action.check_conditions ? 'If its conditions don’t pass, it’s skipped.' : 'Its conditions are ignored, like Run now.'}
        {action.wait ? ' If it fails, this step fails too.' : ''}
      </p>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-500">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.stop_on_error} onChange={e => onChange({ ...action, stop_on_error: e.target.checked })} />
        Stop the routine if this fails
      </label>
    </div>
  );
}

// ------------------------------------------------------------------ notify

type NotifyAction = Extract<Action, { type: 'notify' }>;

export function NotifyFields({ action, onChange, attributes, rooms }: {
  action: NotifyAction; onChange: (a: Action) => void; attributes: AttributeMap; rooms: RoomOption[];
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [picking, setPicking] = useState(false);

  // Insert at the cursor (or the end), then put the cursor after the placeholder.
  // A textarea keeps its selection after losing focus, so the picker can insert where the cursor was.
  const typedIn = useRef(false);
  const insert = (token: string) => {
    const el = box.current;
    const at = el && typedIn.current ? el.selectionStart : action.message.length;
    const end = el && typedIn.current ? el.selectionEnd : at;
    const message = (action.message.slice(0, at) + token + action.message.slice(end)).slice(0, 300);
    onChange({ ...action, message });
    setPicking(false);
    requestAnimationFrame(() => { el?.focus(); el?.setSelectionRange(at + token.length, at + token.length); });
  };

  return (
    <div className="space-y-2">
      <input className={input} maxLength={100} value={action.title ?? ''} placeholder="Title (blank = the routine's name)"
        onChange={e => onChange({ ...action, title: e.target.value || null })} />
      <textarea ref={box} className={`${input} min-h-20`} maxLength={300} value={action.message} onFocus={() => { typedIn.current = true; }}
        placeholder="e.g. The front door has been open for 10 minutes."
        onChange={e => onChange({ ...action, message: e.target.value })} />
      {picking
        ? <ValuePicker attributes={attributes} rooms={rooms} onPick={insert} onClose={() => setPicking(false)} />
        : (
          <button type="button" className="text-xs text-blue-400 hover:text-blue-300 min-h-10" onClick={() => setPicking(true)}>
            + Insert a live value
          </button>
        )}
      <div className="flex gap-2">
        {(['owner', 'everyone'] as const).map(to => (
          <button key={to} type="button" className={chip(action.to === to)} onClick={() => onChange({ ...action, to })}>
            {to === 'owner' ? 'Just the owner' : 'Everyone'}
          </button>
        ))}
      </div>
      <p className="text-xs text-neutral-500">
        Sent to the phones that turned notifications on in Settings → Notifications.
        {action.to === 'owner' ? ' The owner is whoever created the routine.' : ''}
        {' '}Values in {'{braces}'} are filled in when it's sent; temperatures use each person's °F/°C setting.
      </p>
      <label className="flex items-center gap-2 min-h-10 text-xs text-neutral-500">
        <input type="checkbox" className="size-5 shrink-0 accent-blue-500" checked={action.stop_on_error} onChange={e => onChange({ ...action, stop_on_error: e.target.checked })} />
        Stop the routine if this fails
      </label>
    </div>
  );
}

/** Picks a placeholder for a notification: a device reading, a room, what triggered the run, the time, or today's birthdays. */
function ValuePicker({ attributes, rooms, onPick, onClose }: {
  attributes: AttributeMap; rooms: RoomOption[]; onPick: (token: string) => void; onClose: () => void;
}) {
  const devices = Object.entries(attributes)
    .map(([ieee, a]) => ({ ieee, name: a.friendly_name, readings: a.properties.filter(isReading) }))
    .filter(d => d.readings.length > 0)
    .sort((a, b) => a.name.localeCompare(b.name));
  const [device, setDevice] = useState('');
  const chosen = devices.find(d => d.ieee === device);
  const sensorRooms = rooms.filter(r => r.hasSensor);
  const calendarOn = useCalendarEnabled() === true;
  const todoOn = useTodoEnabled() === true;

  return (
    <div className="border border-neutral-800 rounded-lg p-3 space-y-3">
      <div className="flex flex-wrap gap-2">
        <button type="button" className={chip(false)} onClick={() => onPick('{trigger}')}>What triggered it</button>
        <button type="button" className={chip(false)} onClick={() => onPick('{time}')}>The time</button>
        {calendarOn && (
          <button type="button" className={chip(false)} onClick={() => onPick('{calendar:birthdays}')}
            title="Whose birthday it is today, from your calendar. Only sent to you.">Today's birthdays</button>
        )}
        {todoOn && <>
        <button type="button" className={chip(false)} onClick={() => onPick('{todo:frog}')}
          title="Today's frog from your to-do list. Only sent to you.">Today's frog</button>
        <button type="button" className={chip(false)} onClick={() => onPick('{todo:top3}')}
          title="The top three on your to-do list. Only sent to you.">Top 3 to-dos</button>
        <button type="button" className={chip(false)} onClick={() => onPick('{todo:due_today}')}
          title="Your to-dos due today or overdue. Only sent to you.">Due today</button>
        </>}
      </div>
      <div>
        <span className={label}>A device reading</span>
        <select className={input} value={device} onChange={e => setDevice(e.target.value)} aria-label="Device">
          <option value="">Choose a device…</option>
          {devices.map(d => <option key={d.ieee} value={d.ieee}>{d.name}</option>)}
        </select>
        {chosen && (
          <div className="flex flex-wrap gap-2 mt-2">
            {chosen.readings.map(p => (
              <button key={p.property} type="button" className={chip(false)}
                onClick={() => onPick(`{${chosen.name}.${p.property}}`)}>
                {p.property.replace(/_/g, ' ')}
              </button>
            ))}
          </div>
        )}
      </div>
      {sensorRooms.length > 0 && (
        <div>
          <span className={label}>Whether a room is occupied</span>
          <div className="flex flex-wrap gap-2">
            {sensorRooms.map(r => (
              <button key={r.id} type="button" className={chip(false)} onClick={() => onPick(`{room:${r.name}}`)}>{r.name}</button>
            ))}
          </div>
        </div>
      )}
      <button type="button" className="text-xs text-neutral-500 hover:text-neutral-300 min-h-10" onClick={onClose}>Cancel</button>
    </div>
  );
}
