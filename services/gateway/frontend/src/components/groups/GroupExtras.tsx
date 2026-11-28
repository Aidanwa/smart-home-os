import { useEffect, useState } from 'react';
import { ChevronDown, Thermometer } from 'lucide-react';
import type { DeviceState } from '../../hooks/useDevices';
import { request } from '../../lib/api';
import { FALLBACK_MIRED, miredToWarmth, useMiredRanges, warmthToMired, type MiredRange } from '../../lib/colorTemp';
import { reportedColor, useLightCapsMap, type LightCaps } from '../../lib/lightCaps';
import { LightSlider } from '../devices/ColorLightCard';
import { ColorRow, DefaultTransitionSection, EffectsSection } from '../devices/LightExtras';
import { humanize, SettingControl, type SettingItem } from '../devices/AllSettings';

/**
 * Controls for what every device in a group has in common: warmth and colour on the card, and in
 * the group's sheet the effects, "remember warmth while off", default fade and the Z2M settings
 * they all share (GET /api/groups/{name}/settings). Something only some members have stays on
 * those members' own cards.
 */

type Member = [key: string, state: DeviceState];
type Send = (payload: Record<string, unknown>, what?: string) => Promise<unknown>;

const ieeeOf = ([key, s]: Member) => s.ieee_address || key;
const nameOf = ([key, s]: Member) => s.friendly_name || key;

/** What the members share (lights only: any member without warmth or colour turns that off). */
function shared(members: Member[], caps: Record<string, LightCaps>) {
  const all = members.length > 0;
  const memberCaps = members.map(m => caps[ieeeOf(m)]);
  const known = all && memberCaps.every(Boolean);
  return {
    warmth: all && members.every(([, s]) => s.color_temp !== undefined),
    color: known && memberCaps.every(c => c!.color),
    effects: known ? memberCaps[0]!.effects.filter(e => memberCaps.every(c => c!.effects.includes(e))) : [],
    transition: known && memberCaps.every(c => c!.options.includes('transition')),
  };
}

const sameRange = (a: MiredRange, b: MiredRange) => a.min === b.min && a.max === b.max;

/** Warmth and colour rows under the group's brightness, while it's on. */
export function GroupLightRows({ name, members, sendGroupCommand, sendCommand }: {
  name: string;
  members: Member[];
  sendGroupCommand: Send;
  sendCommand: (name: string, payload: Record<string, unknown>) => void;
}) {
  const caps = useLightCapsMap();
  const ranges = useMiredRanges();
  const can = shared(members, caps);
  const rangeOf = (m: Member) => ranges[ieeeOf(m)] ?? FALLBACK_MIRED;

  // Warmth of the lit members showing a white, averaged; colours count separately.
  const lit = members.filter(([, s]) => s.state === 'ON');
  const whites = lit.filter(([, s]) => typeof s.color_temp === 'number' && !reportedColor(s));
  const serverWarmth = whites.length
    ? Math.round(whites.reduce((sum, m) => sum + miredToWarmth(m[1].color_temp as number, rangeOf(m)), 0) / whites.length)
    : 50;
  const [warmth, setWarmth] = useState(serverWarmth);
  const [seen, setSeen] = useState(serverWarmth);
  if (serverWarmth !== seen) { setSeen(serverWarmth); setWarmth(serverWarmth); }

  // The group's colour when every lit member shows the same one.
  const colors = lit.map(([, s]) => reportedColor(s));
  const color = colors.length && colors.every(c => c && c === colors[0]) ? colors[0] : null;

  const setGroupWarmth = (pct: number) => {
    // One group command when the bulbs share a range (the same warmth % is the same mired);
    // otherwise each bulb gets its own, so 70% means 70% of each one's range.
    const first = members[0] && rangeOf(members[0]);
    if (first && members.every(m => sameRange(rangeOf(m), first))) {
      sendGroupCommand({ color_temp: warmthToMired(pct, first) }, `change ${name}’s warmth`);
    } else {
      for (const m of members) sendCommand(nameOf(m), { color_temp: warmthToMired(pct, rangeOf(m)) });
    }
  };

  if (!can.warmth && !can.color) return null;
  return (
    // Keep taps on these from opening the group.
    <div className="flex flex-col gap-1" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
      {can.warmth && (
        <LightSlider
          label={`${name} warmth`}
          icon={<Thermometer size={14} />}
          value={warmth} min={0} max={100} step={1}
          track="bg-gradient-to-r from-[#8cb8ff] via-white to-[#ffb347]"
          onChange={setWarmth}
          onCommit={setGroupWarmth}
          valueText={`${warmth}% warm`}
          shown={whites.length ? `${warmth}%` : '—'}
        />
      )}
      {can.color && (
        <ColorRow name={name} current={color}
          onPick={hex => sendGroupCommand({ color: { hex } }, `change ${name}’s colour`)} />
      )}
    </div>
  );
}

interface GroupSettingsResponse {
  members: number;
  battery_powered: boolean;
  settings: (SettingItem & { mixed?: boolean })[];
}

const sectionBox = 'p-3 rounded-xl border border-neutral-800/50 bg-neutral-900/50';

/** The group sheet's "Settings for the whole group" (collapsed until opened). */
export function GroupSettingsSection({ name, members, sendCommand }: {
  name: string;
  members: Member[];
  sendCommand: (name: string, payload: Record<string, unknown>) => void;
}) {
  const caps = useLightCapsMap();
  const can = shared(members, caps);
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<GroupSettingsResponse | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const url = `/api/groups/${encodeURIComponent(name)}/settings`;
  const memberKey = members.map(ieeeOf).join(',');

  useEffect(() => {
    if (!open) return;
    let live = true;
    fetch(url)
      .then(res => (res.ok ? res.json() : null))
      .then((d: GroupSettingsResponse | null) => { if (live) setData(d); })
      .catch(() => {});
    return () => { live = false; };
  }, [open, url, memberKey]);

  if (!members.length) return null;

  // "Remember warmth while off" (Zigbee execute-if-off, in the state as color_options).
  const remembering = members.map(([, s]) => s.color_options?.execute_if_off === true);
  const allRemember = remembering.every(Boolean);
  const someRemember = !allRemember && remembering.some(Boolean);

  // Live values from the members' states; the fetched value covers fields the device list drops.
  const valueOf = (item: SettingItem & { mixed?: boolean }) => {
    const values = members.map(([, s]) => s[item.property]);
    if (values.every(v => v !== undefined)) {
      const agree = values.every(v => JSON.stringify(v) === JSON.stringify(values[0]));
      return { value: agree ? values[0] : null, mixed: !agree };
    }
    return { value: item.value, mixed: !!item.mixed };
  };

  const save = async (item: SettingItem, value: unknown) => {
    setBusy(item.property);
    const ok = await request(`change ${item.label || humanize(item.property)} on ${name}`, () =>
      fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ property: item.property, value }) }));
    setBusy(null);
    if (ok) setData(d => d && { ...d, settings: d.settings.map(s => (s.property === item.property ? { ...s, value, mixed: false } : s)) });
  };

  return (
    <div className="space-y-3">
      <button onClick={() => setOpen(o => !o)} aria-expanded={open}
        className="w-full flex items-center justify-between text-sm font-medium text-neutral-400 hover:text-neutral-200">
        <span>Settings for the whole group</span>
        <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="space-y-3">
          <p className="text-xs text-neutral-500">
            What every device here has in common. A change goes to all {members.length} of them; anything only some have is on their own cards below.
          </p>
          {can.effects.length > 0 && (
            <EffectsSection name={name} setUrl={`/api/groups/${encodeURIComponent(name)}/set`} effects={can.effects} />
          )}
          {can.warmth && (
            <label className={`${sectionBox} flex items-start justify-between gap-3 cursor-pointer`}>
              <span className="min-w-0">
                <span className="block text-sm text-neutral-200">Remember warmth while off</span>
                <span className="block text-xs text-neutral-500 mt-0.5">
                  Warmth changes made while the lights are off are used when they next turn on.
                  {someRemember && ' Only some of them do now.'}
                </span>
              </span>
              <input type="checkbox" className="size-5 shrink-0 mt-0.5 accent-blue-500" checked={allRemember}
                ref={el => { if (el) el.indeterminate = someRemember; }}
                onChange={e => { for (const m of members) sendCommand(nameOf(m), { color_options: { execute_if_off: e.target.checked } }); }} />
            </label>
          )}
          {can.transition && <DefaultTransitionSection name={name} deviceIds={members.map(ieeeOf)} />}
          {data?.battery_powered && (
            <p className="text-xs text-neutral-500 bg-neutral-900/50 border border-neutral-800/50 rounded-xl p-3">
              Some of these run on battery and sleep most of the time. Wake them just before changing a setting.
            </p>
          )}
          {data && data.settings.length > 0 && (
            <div className="bg-neutral-900/50 rounded-xl border border-neutral-800/50 divide-y divide-neutral-800/50">
              {data.settings.map(item => {
                const { value, mixed } = valueOf(item);
                return (
                  <div key={item.property} className={`flex gap-3 px-3 py-2.5 ${item.type === 'enum' || item.type === 'text'
                    ? 'flex-col' : 'items-center justify-between'}`}>
                    <div className="min-w-0">
                      <div className="text-sm text-neutral-200 [overflow-wrap:anywhere]">{item.label || humanize(item.property)}</div>
                      {item.description && <div className="text-xs text-neutral-500 mt-0.5">{item.description}</div>}
                      {mixed && <div className="text-xs text-amber-400/80 mt-0.5">Different on each device</div>}
                    </div>
                    <SettingControl item={item} value={value} busy={busy === item.property} save={v => save(item, v)} />
                  </div>
                );
              })}
            </div>
          )}
          {data && data.settings.length === 0 && !can.effects.length && !can.warmth && !can.transition && (
            <p className="text-sm text-neutral-500">These devices have no settings in common.</p>
          )}
        </div>
      )}
    </div>
  );
}
