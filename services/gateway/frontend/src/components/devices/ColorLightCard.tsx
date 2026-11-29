import { useEffect, useState } from 'react';
import { Activity, Lightbulb, Moon, Sun, Thermometer } from 'lucide-react';
import type { DeviceState } from '../../hooks/useDevices';
import { isNightLight, isPresenceSensor } from '../../lib/deviceUtils';
import { sinceText, useNow } from '../../hooks/useNow';
import { miredToWarmth, useMiredRange, warmthToMired } from '../../lib/colorTemp';
import { BaseDeviceCard } from './BaseDeviceCard';
import { DayCurveSection } from './DayCurveSection';
import { LightsFollowPresence } from './PresenceCard';
import { useCurveStatus } from '../../hooks/useCurves';
import { reportedColor, useLightCaps } from '../../lib/lightCaps';
import { ColorRow, DefaultTransitionSection, EffectsSection } from './LightExtras';
import { LightSlider } from './LightSlider';
import { LightPanel, TileSlider } from './LightTileControls';

interface Props {
  name: string;
  state: DeviceState;
  sendCommand: (name: string, payload: Record<string, unknown>) => void;
  toggleDevice: (name: string, currentState?: string) => void;
  renameDevice: (oldName: string, newName: string) => void;
  deleteDevice: (name: string, label?: string) => void;
}

/** A night light's last motion and light level, shown whether it's on or off. `last_motion_at` is
 *  added by the gateway. */
function MotionRow({ state }: { state: DeviceState }) {
  const last = sinceText(state.last_motion_at, useNow());
  const here = state.presence ?? state.occupancy;
  return (
    <div className={`flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs ${here ? 'text-emerald-300' : 'text-neutral-400'}`}>
      <Activity size={14} className="shrink-0" aria-hidden />
      <span className="font-medium" title={state.last_motion_at ? new Date(state.last_motion_at).toLocaleString() : undefined}>
        {here ? 'Motion now' : !last ? 'No motion seen yet' : `Last motion ${last === 'just now' ? last : `${last} ago`}`}
      </span>
      {typeof state.illuminance === 'number' && <span className="text-neutral-500">{Math.round(state.illuminance)} lx</span>}
    </div>
  );
}

/** The same in a tile's status line: just the motion. */
function MotionStatus({ state }: { state: DeviceState }) {
  const last = sinceText(state.last_motion_at, useNow());
  const here = state.presence ?? state.occupancy;
  return (
    <span className={here ? 'text-emerald-300' : undefined}>
      {here ? 'Motion now' : !last ? 'No motion yet' : `Motion ${last === 'just now' ? last : `${last} ago`}`}
    </span>
  );
}

/** About the white a warmth % gives (0 = coolest), for the tile's dot and slider. */
const whiteTint = (w: number) => w < 50
  ? `color-mix(in srgb, #fff ${w * 2}%, #a9c8ff)`
  : `color-mix(in srgb, #ffb84d ${(w - 50) * 2}%, #fff)`;

export function ColorLightCard({ name, state, sendCommand, toggleDevice, renameDevice, deleteDevice }: Props) {
  const isOn = state.state === 'ON';

  const serverBrightness = state.brightness ? Math.max(1, Math.round((state.brightness / 254) * 100)) : 0;
  // Colour temperature as warmth, a percentage of this bulb's own range (lib/colorTemp).
  const range = useMiredRange(state.ieee_address);
  const serverWarmth = typeof state.color_temp === 'number' ? miredToWarmth(state.color_temp, range) : 50;
  const [brightness, setBrightness] = useState(serverBrightness);
  const [warmth, setWarmth] = useState(serverWarmth);

  // Follow the bulb when it changes elsewhere (other device, routine, wall switch).
  useEffect(() => setBrightness(serverBrightness), [serverBrightness]);
  useEffect(() => setWarmth(serverWarmth), [serverWarmth]);

  // Colour bulbs (lib/lightCaps): a colour row, effects, and a default fade in the drawer.
  const caps = useLightCaps(state.ieee_address);
  const color = caps?.color ? reportedColor(state) : null;
  const deviceId = state.ieee_address || name;

  // "· Day curve" while it follows one, "· Curve paused" after a change by hand.
  const curve = useCurveStatus()[state.ieee_address ?? ''];
  const curveNote = curve?.enabled ? (curve.paused ? ' · Curve paused' : ' · Day curve') : '';
  const subtitle = (isOn ? `On • ${brightness}%${color ? ' • Colour' : ''}` : 'Off') + curveNote;

  const extras = (
    <>
      {isPresenceSensor(state) && <LightsFollowPresence name={name} state={state} />}
      {!!caps?.effects.length && <EffectsSection name={name} setUrl={`/api/devices/${encodeURIComponent(deviceId)}/set`} effects={caps.effects} />}
      {caps?.options.includes('transition') && <DefaultTransitionSection name={name} deviceIds={[deviceId]} />}
    </>
  );

  const nightLight = isNightLight(state);
  const hasBrightness = state.brightness !== undefined;
  const hasWarmth = state.color_temp !== undefined;
  const sendBrightness = (v: number) => sendCommand(name, { brightness: Math.round((v / 100) * 254) });
  const sendWarmth = (v: number) => sendCommand(name, { color_temp: warmthToMired(v, range) });
  const pickColor = (hex: string) => sendCommand(name, { color: { hex } });
  const tint = color ?? (hasWarmth ? whiteTint(warmth) : '#ffe9c4');
  const tile = {
    icon: nightLight ? <Moon size={18} /> : undefined,
    status: nightLight ? <MotionStatus state={state} /> : (!isOn ? 'Off' : hasBrightness ? `${brightness}%` : 'On') + curveNote,
    action: isOn && (hasWarmth || caps?.color) ? (
      <LightPanel name={name} tint={tint}
        brightness={hasBrightness ? { value: brightness, onChange: setBrightness, onCommit: sendBrightness } : undefined}
        warmth={hasWarmth ? { value: warmth, onChange: setWarmth, onCommit: sendWarmth } : undefined}
        color={caps?.color ? { current: color, onPick: pickColor } : undefined} />
    ) : undefined,
    footer: isOn && hasBrightness ? (
      <TileSlider label={`${name} brightness`} value={brightness} tint={tint} onChange={setBrightness} onCommit={sendBrightness} />
    ) : undefined,
  };

  return (
    <BaseDeviceCard
      name={name}
      state={state}
      tile={tile}
      icon={<Lightbulb size={22} strokeWidth={2.5} />}
      iconColorClass={isOn ? (color ? 'bg-neutral-800' : 'bg-yellow-500/10 text-yellow-500') : 'bg-neutral-800 text-neutral-500'}
      iconStyle={isOn && color ? { color } : undefined}
      subtitle={subtitle}
      onToggle={() => toggleDevice(name, state.state)}
      advancedConfig={state.color_temp !== undefined ? (
        <div className="space-y-3">
        {state.ieee_address && <DayCurveSection ieee={state.ieee_address} name={name} />}
        {/* Zigbee "execute if off": the bulb stores warmth changes sent while it's off (a sunset
            routine) and comes on with them. Z2M keeps the setting in the state as color_options. */}
        <label className="flex items-start justify-between gap-3 p-3 rounded-xl border border-neutral-800/50 bg-neutral-900/50 cursor-pointer">
          <span className="min-w-0">
            <span className="block text-sm text-neutral-200">Remember warmth while off</span>
            <span className="block text-xs text-neutral-500 mt-0.5">
              Warmth changes made while the light is off, like a sunset routine’s, are used when it next turns on.
              Brightness can’t be stored this way: setting it turns the light on.
            </span>
          </span>
          <input type="checkbox" className="size-5 shrink-0 mt-0.5 accent-blue-500"
            checked={state.color_options?.execute_if_off === true}
            onChange={e => sendCommand(name, { color_options: { execute_if_off: e.target.checked } })} />
        </label>
        {extras}
        </div>
      ) : state.ieee_address && state.brightness !== undefined ? (
        <div className="space-y-3">
          <DayCurveSection ieee={state.ieee_address} name={name} />
          {extras}
        </div>
      ) : undefined}
      renameDevice={renameDevice}
      deleteDevice={deleteDevice}
    >
      {(isOn || isPresenceSensor(state)) && (
        <div className="w-full flex flex-col gap-1">
          {isPresenceSensor(state) && <MotionRow state={state} />}
          {isOn && <>
          {state.brightness !== undefined && (
            <LightSlider
              label={`${name} brightness`}
              icon={<Sun size={14} />}
              value={brightness}
              min={1}
              max={100}
              step={1}
              track="bg-gradient-to-r from-neutral-800 to-white"
              onChange={setBrightness}
              onCommit={sendBrightness}
              valueText={`${brightness}%`}
            />
          )}
          {state.color_temp !== undefined && (
            <LightSlider
              label={`${name} warmth`}
              icon={<Thermometer size={14} />}
              value={warmth}
              min={0}
              max={100}
              step={1}
              track="bg-gradient-to-r from-[#8cb8ff] via-white to-[#ffb347]"
              onChange={setWarmth}
              onCommit={sendWarmth}
              valueText={`${warmth}% warm`}
              shown={color ? '—' : `${warmth}%`}
            />
          )}
          {caps?.color && <ColorRow name={name} current={color} onPick={pickColor} />}
          </>}
        </div>
      )}
    </BaseDeviceCard>
  );
}
