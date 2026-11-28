import { useEffect, useRef, useState } from 'react';
import { Palette } from 'lucide-react';
import { toast } from 'sonner';
import { request } from '../../lib/api';
import { COLOR_SWATCHES, effectLabel } from '../../lib/lightCaps';
import { NumberField } from '../routines/NumberField';

const sectionBox = 'p-3 rounded-xl border border-neutral-800/50 bg-neutral-900/50';

/**
 * Colour row on a colour bulb's card: quick swatches plus a custom picker. `current` is the colour
 * the bulb reports (null while it shows a white, i.e. after the warmth slider).
 */
export function ColorRow({ name, current, onPick }: { name: string; current: string | null; onPick: (hex: string) => void }) {
  // The native picker reports every drag step; send once it settles.
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // What you're dragging to, until the bulb reports a new colour (then the report wins).
  const [custom, setCustom] = useState<{ hex: string; base: string | null } | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const shown = (custom && custom.base === current ? custom.hex : current) ?? '#ffffff';

  return (
    <div data-control className="flex flex-wrap items-center gap-1.5 pt-1">
      {COLOR_SWATCHES.map(s => (
        <button key={s.hex} type="button" aria-label={`${name}: ${s.name}`} title={s.name}
          onClick={() => { setCustom(null); onPick(s.hex); }}
          className="size-8 rounded-full border-2 border-neutral-800 shadow-sm outline-none focus-visible:ring-2 focus-visible:ring-blue-400 active:scale-95 transition-transform"
          style={{ background: s.hex }} />
      ))}
      <label title="Choose any colour"
        className={`relative size-8 rounded-full border-2 flex items-center justify-center cursor-pointer overflow-hidden focus-within:ring-2 focus-within:ring-blue-400 ${current ? 'border-white' : 'border-neutral-700'}`}
        style={{ background: current ? shown : 'conic-gradient(red, yellow, lime, cyan, blue, magenta, red)' }}>
        {!current && <Palette size={14} className="text-white drop-shadow" aria-hidden />}
        <input type="color" aria-label={`${name}: any colour`} value={shown}
          className="absolute inset-0 opacity-0 cursor-pointer"
          onChange={e => {
            const hex = e.target.value;
            setCustom({ hex, base: current });
            if (timer.current) clearTimeout(timer.current);
            timer.current = setTimeout(() => onPick(hex), 350);
          }} />
      </label>
    </div>
  );
}

const STOPS = new Set(['stop_effect', 'finish_effect', 'stop_colorloop', 'stop_hue_effect']);

/** Effects from the bulb's own list (Z2M), with Blink first: the quickest way to find a bulb. */
export function EffectsSection({ name, deviceId, effects }: { name: string; deviceId: string; effects: string[] }) {
  const [last, setLast] = useState<string | null>(null);
  const starts = [...effects.filter(e => e === 'blink'), ...effects.filter(e => e !== 'blink' && !STOPS.has(e))];
  const stop = last === 'colorloop' && effects.includes('stop_colorloop') ? 'stop_colorloop'
    : effects.includes('stop_effect') ? 'stop_effect' : effects.includes('stop_hue_effect') ? 'stop_hue_effect' : null;

  const send = async (effect: string) => {
    const ok = await request(`start ${effectLabel(effect).toLowerCase()} on ${name}`, () =>
      fetch(`/api/devices/${encodeURIComponent(deviceId)}/set`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ effect }),
      }));
    if (ok) setLast(STOPS.has(effect) ? null : effect);
  };

  if (!starts.length) return null;
  return (
    <div className={sectionBox}>
      <span className="block text-sm text-neutral-200">Effects</span>
      <span className="block text-xs text-neutral-500 mt-0.5">Blink shows which bulb this is. A colour loop runs until you stop it or change the light.</span>
      <div className="flex flex-wrap gap-1.5 mt-2">
        {starts.map(e => (
          <button key={e} type="button" onClick={() => send(e)}
            className={`px-3 min-h-10 rounded-lg text-sm border ${last === e ? 'border-blue-500 bg-blue-600/15 text-blue-200' : 'border-neutral-800 bg-neutral-950 text-neutral-300 hover:border-neutral-600'}`}>
            {effectLabel(e)}
          </button>
        ))}
        {stop && (
          <button type="button" onClick={() => send(stop)}
            className="px-3 min-h-10 rounded-lg text-sm border border-neutral-800 bg-neutral-950 text-neutral-400 hover:border-neutral-600">
            Stop
          </button>
        )}
      </div>
    </div>
  );
}

/** Z2M's per-device "transition" option: how long every change without its own fade takes. */
export function DefaultTransitionSection({ name, deviceId }: { name: string; deviceId: string }) {
  const [loaded, setLoaded] = useState<{ supported: boolean; value: number | null } | null>(null);
  const [draft, setDraft] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    fetch(`/api/devices/${encodeURIComponent(deviceId)}/options`)
      .then(res => (res.ok ? res.json() : null))
      .then((d: { supported: string[]; values: Record<string, number | null> } | null) => {
        if (live && d) setLoaded({ supported: d.supported.includes('transition'), value: d.values.transition ?? null });
      })
      .catch(() => {});
    return () => { live = false; };
  }, [deviceId]);

  if (!loaded?.supported) return null;
  const on = loaded.value !== null && loaded.value > 0;

  const save = async (value: number | null) => {
    if (value === loaded.value) return;
    setBusy(true);
    const ok = await request(`change ${name}’s default fade`, () =>
      fetch(`/api/devices/${encodeURIComponent(deviceId)}/options`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ transition: value }),
      }));
    setBusy(false);
    if (ok) {
      setLoaded({ supported: true, value });
      toast.success(value ? `${name} now fades over ${value} s` : `${name} now changes instantly`);
    }
  };

  return (
    <div className={sectionBox}>
      <label className="flex items-start justify-between gap-3 cursor-pointer">
        <span className="min-w-0">
          <span className="block text-sm text-neutral-200">Fade every change</span>
          <span className="block text-xs text-neutral-500 mt-0.5">
            On/off, brightness, warmth and colour changes fade instead of jumping, unless a routine sets its own transition.
          </span>
        </span>
        <input type="checkbox" disabled={busy} className="size-5 shrink-0 mt-0.5 accent-blue-500" checked={on}
          onChange={e => save(e.target.checked ? 1 : null)} />
      </label>
      {on && (
        <span className="flex items-center gap-2 mt-2"
          onBlur={() => { if (draft !== null) save(draft); setDraft(null); }}
          onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLElement).blur(); }}>
          <span className="text-xs text-neutral-400 flex-1">Fade time</span>
          <NumberField value={draft ?? loaded.value} onChange={setDraft} min={0.1} max={60} ariaLabel={`${name} fade time in seconds`}
            className={`w-20 bg-neutral-950 border border-neutral-800 rounded-lg px-2 min-h-10 text-sm text-right tabular-nums ${busy ? 'opacity-60' : ''}`} />
          <span className="text-xs text-neutral-500">s</span>
        </span>
      )}
    </div>
  );
}
