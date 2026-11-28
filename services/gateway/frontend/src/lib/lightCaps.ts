import { useEffect, useState } from 'react';

/**
 * What a light can do beyond on/off, brightness and warmth (GET /api/devices/capabilities, from
 * Z2M's definitions; core/device_caps.py on the gateway): colour, light effects, and the Z2M
 * device options it takes. Fetched once per page load and shared, like lib/colorTemp's ranges.
 */
export interface LightCaps {
  color: boolean;
  color_modes: string[];
  effects: string[];
  options: string[];
}

let cache: Promise<Record<string, LightCaps>> | null = null;

export function loadLightCaps(): Promise<Record<string, LightCaps>> {
  cache ??= fetch('/api/devices/capabilities')
    .then(res => (res.ok ? res.json() : {}))
    .catch(() => { cache = null; return {}; });
  return cache;
}

/** Every light's capabilities, keyed by IEEE ({} until loaded). */
export function useLightCapsMap(): Record<string, LightCaps> {
  const [caps, setCaps] = useState<Record<string, LightCaps>>({});
  useEffect(() => { let live = true; loadLightCaps().then(c => live && setCaps(c)); return () => { live = false; }; }, []);
  return caps;
}

export function useLightCaps(ieee: string | undefined): LightCaps | undefined {
  const map = useLightCapsMap();
  return ieee ? map[ieee] : undefined;
}

// ------------------------------------------------------------------ colour maths

const hex2 = (n: number) => Math.round(Math.min(255, Math.max(0, n))).toString(16).padStart(2, '0');
const toHex = (r: number, g: number, b: number) => `#${hex2(r)}${hex2(g)}${hex2(b)}`;

/** Hue 0-360, saturation 0-100, at full value. */
export function hsToHex(h: number, s: number): string {
  const sat = Math.min(100, Math.max(0, s)) / 100;
  const f = (n: number) => {
    const k = (n + h / 60) % 6;
    return 255 * (1 - sat * Math.max(0, Math.min(k, 4 - k, 1)));
  };
  return toHex(f(5), f(3), f(1));
}

/** CIE x/y at full brightness (wide-gamut D65 conversion, the one Hue documents). */
export function xyToHex(x: number, y: number): string {
  if (y <= 0) return '#ffffff';
  const Y = 1, X = (Y / y) * x, Z = (Y / y) * (1 - x - y);
  let r = X * 1.656492 - Y * 0.354851 - Z * 0.255038;
  let g = -X * 0.707196 + Y * 1.655397 + Z * 0.036152;
  let b = X * 0.051713 - Y * 0.121364 + Z * 1.01153;
  const gamma = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);
  [r, g, b] = [gamma(Math.max(0, r)), gamma(Math.max(0, g)), gamma(Math.max(0, b))];
  const m = Math.max(r, g, b, 1e-6);
  return toHex((r / m) * 255, (g / m) * 255, (b / m) * 255);
}

/** The colour a light reports, as hex, or null when it's showing a white (color_mode color_temp). */
export function reportedColor(state: { [key: string]: unknown }): string | null {
  const c = state.color as { x?: number; y?: number; hue?: number; saturation?: number } | undefined;
  if (!c || state.color_mode === 'color_temp' || !state.color_mode) return null;
  if (state.color_mode === 'hs' && typeof c.hue === 'number' && typeof c.saturation === 'number') return hsToHex(c.hue, c.saturation);
  if (typeof c.x === 'number' && typeof c.y === 'number') return xyToHex(c.x, c.y);
  if (typeof c.hue === 'number' && typeof c.saturation === 'number') return hsToHex(c.hue, c.saturation);
  return null;
}

/** Quick picks for the light card and routine editor. */
export const COLOR_SWATCHES: { name: string; hex: string }[] = [
  { name: 'Red', hex: '#ff0000' },
  { name: 'Orange', hex: '#ff6a00' },
  { name: 'Yellow', hex: '#ffd000' },
  { name: 'Green', hex: '#00ff3c' },
  { name: 'Cyan', hex: '#00e5ff' },
  { name: 'Blue', hex: '#0040ff' },
  { name: 'Purple', hex: '#8a00ff' },
  { name: 'Pink', hex: '#ff2fa8' },
];

/** Plain names for Z2M's effect values. */
export const EFFECT_LABELS: Record<string, string> = {
  blink: 'Blink', breathe: 'Breathe', okay: 'Okay', channel_change: 'Channel change',
  finish_effect: 'Finish effect', stop_effect: 'Stop effect', colorloop: 'Colour loop',
  stop_colorloop: 'Stop colour loop', stop_hue_effect: 'Stop effect',
};
export const effectLabel = (e: string) =>
  EFFECT_LABELS[e] ?? e.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
