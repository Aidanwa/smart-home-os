import type { DeviceState } from '../hooks/useDevices';

export type DeviceCategory = 'Lights' | 'Night Lights' | 'Smart Plugs' | 'Presence' | 'Sensors' | 'Remotes' | 'Switches' | 'Other';

/** What a device is, judged from the fields it reports. Both the Home sections and the card
 *  renderer use this, so a device can't be listed as one thing and drawn as another. */
export type DeviceKind = 'light' | 'plug' | 'climate' | 'presence' | 'sensor' | 'remote' | 'switch' | 'other';

/** Event-style sensor readings, in the order a card shows them. */
export const SENSOR_FIELDS = ['contact', 'water_leak', 'smoke', 'vibration'] as const;

/** Is someone there? mmWave sensors report `presence`, PIR motion sensors `occupancy`. */
export function isPresenceSensor(state: DeviceState): boolean {
  return state.presence !== undefined || state.occupancy !== undefined;
}

export function getDeviceKind(state: DeviceState): DeviceKind {
  if (state.brightness !== undefined || state.color_temp !== undefined) return 'light';
  if (typeof state.state === 'string' && (state.power !== undefined || state.energy !== undefined)) return 'plug';
  if (typeof state.state === 'string') return 'switch';
  if (isPresenceSensor(state)) return 'presence';
  if (SENSOR_FIELDS.some((f) => state[f] !== undefined)) return 'sensor';
  if (state.temperature !== undefined || state.humidity !== undefined) return 'climate';
  if ('action' in state) return 'remote';
  return 'other';
}

const CATEGORY: Record<DeviceKind, DeviceCategory> = {
  light: 'Lights',
  plug: 'Smart Plugs',
  switch: 'Switches',
  presence: 'Presence',
  sensor: 'Sensors',
  climate: 'Sensors',
  remote: 'Remotes',
  other: 'Other',
};

/** A light with a motion sensor built in. It's still a light ("Lights off", day curves, routines), but
 *  has its own Home section. */
export function isNightLight(state: DeviceState): boolean {
  return getDeviceKind(state) === 'light' && isPresenceSensor(state);
}

export function getDeviceCategory(state: DeviceState): DeviceCategory {
  return isNightLight(state) ? 'Night Lights' : CATEGORY[getDeviceKind(state)];
}

/** Battery-powered devices that need attention soon. */
export function isBatteryLow(state: DeviceState): boolean {
  return state.battery_low === true || (typeof state.battery === 'number' && state.battery <= 15);
}

/** A sensor's temperature as shown on cards, in the user's unit (Settings → Account, `useTempUnit`).
 *  Z2M always reports °C. */
export function formatTemperature(state: DeviceState, unit: 'F' | 'C'): { value: number; unit: 'F' | 'C' } | null {
  if (typeof state.temperature !== 'number') return null;
  return unit === 'C'
    ? { value: Math.round(state.temperature * 10) / 10, unit: 'C' }
    : { value: Math.round(state.temperature * 9 / 5 + 32), unit: 'F' };
}
