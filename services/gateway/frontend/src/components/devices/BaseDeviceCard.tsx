import { useState } from 'react';
import { BatteryLow, Download, Loader2, MoreHorizontal } from 'lucide-react';
import type { DeviceState } from '../../hooks/useDevices';
import { isBatteryLow } from '../../lib/deviceUtils';
import { usePending } from '../../lib/api';
import { useCardStyle } from '../../lib/cardStyle';
import { DeviceConfigDrawer } from './DeviceConfigDrawer';

/** What a card shows as a tile (lib/cardStyle). `children` isn't drawn there, so a card whose main
 *  reading is in them must give a `status`. */
export interface TileContent {
  /** Default: the card's icon. */
  icon?: React.ReactNode;
  /** One line under the name. Default: the subtitle. */
  status?: React.ReactNode;
  /** A small button beside ⋯. */
  action?: React.ReactNode;
  /** One slim control along the bottom. */
  footer?: React.ReactNode;
}

interface BaseDeviceCardProps {
  name: string;
  state: DeviceState;
  icon: React.ReactNode;
  iconColorClass?: string;
  /** Inline icon style (a colour bulb's icon takes its colour). */
  iconStyle?: React.CSSProperties;
  subtitle?: React.ReactNode;
  /** Draw the card lit, as a light that's on is (default: `state.state === 'ON'`). */
  active?: boolean;
  /** When set, tapping anywhere on the card (outside its own controls) calls it. */
  onToggle?: () => void;
  children?: React.ReactNode;
  tile?: TileContent;
  advancedConfig?: React.ReactNode;
  /** Settings advancedConfig already shows, left out of the drawer's "All settings". */
  handledSettings?: string[];
  renameDevice: (oldName: string, newName: string) => void;
  deleteDevice: (deviceId: string, label?: string) => void;
}

export function BaseDeviceCard({
  name,
  state,
  icon,
  iconColorClass = 'text-neutral-500 bg-neutral-800',
  iconStyle,
  subtitle,
  active,
  onToggle,
  children,
  tile,
  advancedConfig,
  handledSettings,
  renameDevice,
  deleteDevice,
}: BaseDeviceCardProps) {
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const isOn = active ?? state.state === 'ON';
  const lowBattery = isBatteryLow(state);
  // Z2M's OTA status: update.state is idle | available | scheduled | updating
  const ota = state.update?.state;
  const otaProgress = typeof state.update?.progress === 'number' ? Math.round(state.update.progress) : null;
  // A command is on its way; ignore further taps until the device answers (or fails),
  // otherwise a second tap would flip it back based on the not-yet-updated state.
  const busy = usePending(name);
  // A member with view-only access (core/access.py on the hub): show it, but no controls.
  const viewOnly = state.access === 'view';
  const toggle = viewOnly ? undefined : onToggle;
  const asTile = useCardStyle() === 'tile';
  const status = tile?.status ?? subtitle;

  const toggleButton = (radius: string) => toggle && (
    <button
      type="button"
      onClick={() => { if (!busy) toggle(); }}
      aria-pressed={isOn}
      aria-label={`${name}: ${isOn ? 'on' : 'off'}. Turn ${isOn ? 'off' : 'on'}`}
      className={`absolute inset-0 ${radius} cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-blue-400`}
    />
  );

  return (
    <>
      {asTile ? (
        // Every tile is the same height, on or off, so Home doesn't move when something changes.
        // Pointer events work as on the full card below.
        <div aria-busy={busy} className={`relative flex flex-col h-[116px] min-w-0 w-full pt-2 px-2.5 pb-1 rounded-[18px] border transition-colors duration-300 ${
          isOn ? 'bg-neutral-800/80 border-neutral-700' : 'bg-neutral-900/40 border-neutral-800/50'
        } ${toggle ? 'hover:border-neutral-600' : ''}`}>
          {toggleButton('rounded-[18px]')}
          <div className="relative flex items-center h-9 pointer-events-none">
            <div className={`size-[34px] mr-auto flex items-center justify-center rounded-full shrink-0 transition-colors [&_svg]:size-[18px] ${iconColorClass}`} style={iconStyle}>
              {busy ? <Loader2 className="animate-spin" aria-label="Sending" /> : tile?.icon ?? icon}
            </div>
            {lowBattery && <BatteryLow size={16} className="shrink-0 mx-0.5 text-amber-400" aria-label="Low battery" />}
            {(ota === 'available' || ota === 'scheduled' || ota === 'updating') && (
              <Download size={14} className={`shrink-0 mx-0.5 text-sky-400 ${ota === 'updating' ? 'animate-pulse' : ''}`}
                aria-label={ota === 'updating' ? 'Updating firmware' : `Firmware update ${ota === 'scheduled' ? 'scheduled' : 'available'}`} />
            )}
            {!viewOnly && tile?.action}
            <button type="button" onClick={() => setIsDrawerOpen(true)} aria-label={`Settings for ${name}`} title="Device settings"
              className="pointer-events-auto flex size-9 -mr-1 shrink-0 items-center justify-center rounded-full text-neutral-500 hover:text-white hover:bg-neutral-700/60 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
              <MoreHorizontal size={18} />
            </button>
          </div>
          <div className="relative mt-1 min-w-0 pointer-events-none">
            <h3 title={name} className={`text-sm font-medium leading-tight text-neutral-200 ${
              tile?.footer ? 'truncate' : 'line-clamp-2 [overflow-wrap:anywhere]'}`}>{name}</h3>
            {(status || viewOnly) && (
              <div className="truncate text-xs text-neutral-400 tabular-nums mt-0.5">
                {status}{status && viewOnly && ' · '}{viewOnly && 'View only'}
              </div>
            )}
          </div>
          {tile?.footer && (
            <div inert={viewOnly || undefined} className={`relative mt-auto pointer-events-none ${viewOnly ? 'opacity-60' : '[&_[data-control]]:pointer-events-auto'}`}>
              {tile.footer}
            </div>
          )}
        </div>
      ) : (
      <>
      {/* The toggle is a full-size button behind the content; the content ignores pointer
          events except for the real controls (⋯ and sliders), which sit above it. */}
      <div aria-busy={busy} className={`relative flex flex-col justify-between p-4 min-h-[150px] w-full rounded-3xl border transition-all duration-300 ${
        isOn ? 'bg-neutral-800/80 border-neutral-700 shadow-lg shadow-black/20' : 'bg-neutral-900/40 border-neutral-800/50'
      } ${toggle ? 'hover:border-neutral-600 active:scale-[0.99]' : ''}`}>
        {toggleButton('rounded-3xl')}

        {/* Top row: icon, battery warning, settings */}
        <div className="relative flex justify-between items-start pointer-events-none">
          <div className={`p-2.5 rounded-full transition-colors flex-shrink-0 ${iconColorClass}`} style={iconStyle}>
            {icon}
          </div>
          <div className="flex items-center gap-1">
            {busy && (
              <Loader2 size={16} className="animate-spin text-neutral-400" aria-label="Sending" />
            )}
            {lowBattery && (
              <span className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-400 text-[11px] font-medium">
                <BatteryLow size={12} /> Low battery
              </span>
            )}
            {(ota === 'available' || ota === 'scheduled' || ota === 'updating') && (
              // Opens the drawer, which has the Install button and the progress bar.
              <button
                type="button"
                onClick={() => setIsDrawerOpen(true)}
                aria-label={ota === 'updating'
                  ? `${name}: updating firmware${otaProgress !== null ? `, ${otaProgress}%` : ''}`
                  : `${name}: firmware update ${ota === 'scheduled' ? 'scheduled' : 'available'}. Open settings`}
                className="pointer-events-auto flex items-center gap-1 px-2 min-h-7 rounded-full bg-sky-500/10 text-sky-400 text-[11px] font-medium hover:bg-sky-500/20 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                {ota === 'updating'
                  ? <><Loader2 size={12} className="animate-spin" /> {otaProgress !== null ? `${otaProgress}%` : 'Updating'}</>
                  : <><Download size={12} /> {ota === 'scheduled' ? 'Scheduled' : 'Update'}</>}
              </button>
            )}
            <button
              type="button"
              onClick={() => setIsDrawerOpen(true)}
              aria-label={`Settings for ${name}`}
              title="Device settings"
              className="pointer-events-auto p-2 rounded-full text-neutral-500 hover:text-white hover:bg-neutral-700/60 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
            >
              <MoreHorizontal size={18} />
            </button>
          </div>
        </div>

        {/* Middle row: the card's own controls or reading */}
        {children && (
          <div inert={viewOnly || undefined} className={`relative flex-grow flex items-center justify-center pt-2 pointer-events-none ${viewOnly ? 'opacity-60' : '[&_[data-control]]:pointer-events-auto'}`}>
            {children}
          </div>
        )}

        {/* Bottom row: name and status */}
        <div className={`relative mt-auto pointer-events-none ${children ? 'pt-4' : 'pt-3'}`}>
          <h3 className="font-semibold text-base leading-tight text-neutral-200 line-clamp-2 pr-2 [overflow-wrap:anywhere]">
            {name}
          </h3>
          {(subtitle || viewOnly) && (
            <p className="text-xs font-medium text-neutral-500 mt-0.5">
              {subtitle}{subtitle && viewOnly && ' · '}{viewOnly && 'View only'}
            </p>
          )}
        </div>
      </div>

      </>
      )}

      <DeviceConfigDrawer
        name={name}
        state={state}
        isOpen={isDrawerOpen}
        onOpenChange={setIsDrawerOpen}
        advancedConfig={viewOnly ? undefined : advancedConfig}
        handledSettings={handledSettings}
        renameDevice={renameDevice}
        deleteDevice={deleteDevice}
      />
    </>
  );
}
