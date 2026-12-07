// services/gateway/frontend/src/App.tsx
import { ErrorBoundary } from './components/ErrorBoundary';
import { useState, useMemo, useEffect, type ComponentProps } from 'react';
import { useDevices, type DeviceState } from './hooks/useDevices';
import { AuthProvider, useAuth } from './context/AuthContext';
import {
  Lightbulb, Moon, Zap, Thermometer, ToggleRight, Box, Gamepad2, DoorOpen, MapPinOff, Power, PowerOff, ChevronDown, Plug, RefreshCw, PersonStanding
} from 'lucide-react';
import { toast } from 'sonner';
import { getDeviceCategory, isPresenceSensor } from './lib/deviceUtils';
import { CARD_GRID, useCardStyle } from './lib/cardStyle';
import { useRoomIndex } from './hooks/useRoomIndex';
import { formatFloorName } from './components/rooms/constants';
import { DeviceCategorySection } from './components/devices/DeviceCategorySection';
import type { DeviceSection } from './components/devices/DeviceCategorySection';
import { GroupsView } from './components/groups/GroupsView';
import { PairingButton } from './components/devices/PairingButton';
import { AgentChat } from './components/agent/AgentChat';
import { AgentChatProvider, useAgentChat } from './hooks/useAgentChat';
import { LoginCard } from './components/auth/LoginCard';
import { Sidebar } from './components/layout/Sidebar';
import { ConnectionBanner } from './components/layout/ConnectionBanner';
import { HealthButton } from './components/layout/HealthStatus';
import { PresenceChip } from './components/layout/PresenceChip';
import { useSystemHealth } from './hooks/useSystemHealth';
import { SettingsView } from './components/settings/SettingsView';
import { RoomsView } from './components/rooms/RoomsView';
import { RoutinesView } from './components/routines/RoutinesView';
import { HealthView } from './components/health/HealthView';
import { TodoView } from './components/todos/TodoView';
import { useHealthEnabled } from './lib/health';
import { useTodoEnabled } from './lib/todo';
import { useRoutineAlerts } from './hooks/useRoutines';

const TABS = ['home', 'agent', 'routines', 'health', 'todo', 'settings'] as const;
type Tab = typeof TABS[number];

/** The tab lives in the URL hash (#routines), so refresh, Back and links work. Spotify's
 *  sign-in comes back with ?code=..., which Settings handles, so land there. A tab may take a
 *  sub-path (#routines/history/<id>, from a notification); the tab itself handles that part. */
function tabFromUrl(): Tab {
  if (new URLSearchParams(window.location.search).has('code')) return 'settings';
  const h = window.location.hash.slice(1).split('/')[0];
  return (TABS as readonly string[]).includes(h) ? (h as Tab) : 'home';  // #rooms is Home's Rooms view
}

/** Rooms used to be its own tab. A #rooms link becomes #home with Home's view set to Rooms. */
function roomsLink(): boolean {
  if (window.location.hash.slice(1).split('/')[0] !== 'rooms') return false;
  try { localStorage.setItem('home.view', 'rooms'); } catch { /* private mode */ }
  history.replaceState(null, '', '#home');
  return true;
}
roomsLink();  // a link that opened the app

/** A choice from a fixed list, remembered in localStorage (per device; harmless if unavailable). */
function useStoredChoice<T extends string>(key: string, options: readonly T[], fallback: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const v = localStorage.getItem(key);
      return options.includes(v as T) ? (v as T) : fallback;
    } catch { return fallback; }
  });
  const set = (v: T) => {
    setValue(v);
    try { localStorage.setItem(key, v); } catch { /* private mode */ }
  };
  return [value, set] as const;
}

/** The nav, with a dot on Agent when a reply arrived while you were on another tab. */
function Nav(props: ComponentProps<typeof Sidebar>) {
  const { unread } = useAgentChat();
  return <Sidebar {...props} dots={unread ? { agent: 'New reply from the assistant' } : {}} />;
}

// Heavy functional hooks are isolated into this sub-component to ensure they remain safely suspended from execution until authentication settles
function AuthenticatedDashboard() {
  const cardStyle = useCardStyle();
  const { devices, loadState, reloadDevices, realtime, toggleDevice, sendCommand, permitJoin, renameDevice, deleteDevice } = useDevices();
  const { user, can } = useAuth();
  const health = useSystemHealth();  // one poll, shared by the sidebar and the phone header
  
  const [urlTab, setTabState] = useState<Tab>(tabFromUrl);
  // Tabs a member's account can't use are hidden, and a link to one lands on Home.
  const healthOn = useHealthEnabled();  // Settings → Account → Health adds the tab
  const todoOn = useTodoEnabled();  // and To-do list adds its own
  const hiddenTabs: Tab[] = [...(can('assistant') ? [] : ['agent' as const]), ...(can('routines') ? [] : ['routines' as const]),
    ...(healthOn ? [] : ['health' as const]), ...(todoOn ? [] : ['todo' as const])];
  const activeTab: Tab = hiddenTabs.includes(urlTab) ? 'home' : urlTab;
  useEffect(() => {
    const onHash = () => setTabState(tabFromUrl());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  // Each tab change is a history entry (via hashchange), so the phone's Back goes to the previous tab.
  const setActiveTab = (tab: Tab) => {
    if (tab === activeTab) return;
    window.location.hash = tab;
  };
  const routineAlerts = useRoutineAlerts(activeTab === 'routines');
  // Home's view and sort choices are remembered on this device.
  const [dashboardView, setDashboardView] = useStoredChoice('home.view', ['devices', 'groups', 'rooms'] as const, 'devices');
  // Rooms used to be its own tab: a #rooms link opens Home on the Rooms view (on load, see roomsLink).
  useEffect(() => {
    const fromLink = () => { if (roomsLink()) setDashboardView('rooms'); };
    window.addEventListener('hashchange', fromLink);
    return () => window.removeEventListener('hashchange', fromLink);
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  const [sortMode, setSortMode] = useStoredChoice('home.sort', ['type', 'room', 'alphabetical'] as const, 'type');
  const roomIndex = useRoomIndex(activeTab === 'home' && dashboardView === 'devices' && sortMode === 'room');

  const displaySections = useMemo(() => {
    const activeDevices = Object.entries(devices)
      .filter(([name]) => name !== 'bridge')
      .map(([name, state]) => ({ name, state }));

    // Keys are IEEE addresses; sort by the name people see.
    const label = (d: { name: string; state: DeviceState }) => (d.state.friendly_name as string | undefined) ?? d.name;
    if (sortMode === 'alphabetical') {
      return [{ id: 'all', title: null, devices: activeDevices.sort((a, b) => label(a).localeCompare(label(b))) }] as DeviceSection[];
    }

    if (sortMode === 'room') {
      if (!roomIndex) return [];  // still loading the floor plan
      const multiFloor = new Set(roomIndex.rooms.map(r => r.floor)).size > 1;
      const sections: DeviceSection[] = roomIndex.rooms.map(r => ({
        id: `room-${r.id}`, title: multiFloor ? `${r.name} · ${formatFloorName(r.floor)}` : r.name, icon: <DoorOpen size={18} />, devices: [],
      }));
      const byId = new Map(roomIndex.rooms.map((r, i) => [r.id, sections[i]]));
      const unplaced: DeviceSection = { id: 'room-none', title: 'Not in a room', icon: <MapPinOff size={18} />, devices: [] };
      // Within a room: by type, in the by-type view's section order, then by name.
      const typeOrder = ['Lights', 'Night Lights', 'Smart Plugs', 'Presence', 'Sensors', 'Remotes', 'Switches', 'Other'];
      const rank = (d: { state: DeviceState }) => typeOrder.indexOf(getDeviceCategory(d.state));
      activeDevices.sort((a, b) => rank(a) - rank(b) || label(a).localeCompare(label(b))).forEach(d => {
        const room = roomIndex.roomOf[d.state.ieee_address ?? d.name];
        ((room && byId.get(room)) || unplaced).devices.push(d);
      });
      // Rooms with a presence or motion sensor say whether someone's there.
      for (const s of sections) {
        const sensors = s.devices.filter(d => isPresenceSensor(d.state));
        if (!sensors.length) continue;
        const here = sensors.some(d => d.state.presence !== undefined ? d.state.presence === true : d.state.occupancy === true);
        s.badge = (
          <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium normal-case tracking-normal ${here ? 'bg-emerald-500/15 text-emerald-300' : 'bg-neutral-800 text-neutral-500'}`}>
            {here ? 'Occupied' : 'Empty'}
          </span>
        );
      }
      return [...sections, unplaced].filter(s => s.devices.length > 0);
    }

    const groups: Record<string, DeviceSection> = {
      'Lights': { id: 'lights', title: 'Lights', icon: <Lightbulb size={18} />, devices: [] },
      'Night Lights': { id: 'night-lights', title: 'Night Lights', icon: <Moon size={18} />, devices: [] },
      'Smart Plugs': { id: 'plugs', title: 'Smart Plugs', icon: <Zap size={18} />, devices: [] },
      'Presence': { id: 'presence', title: 'Presence', icon: <PersonStanding size={18} />, devices: [] },
      'Sensors': { id: 'sensors', title: 'Sensors', icon: <Thermometer size={18} />, devices: [] },
      'Remotes': { id: 'remotes', title: 'Remotes', icon: <Gamepad2 size={18} />, devices: [] },
      'Switches': { id: 'switches', title: 'Switches', icon: <ToggleRight size={18} />, devices: [] },
      'Other': { id: 'other', title: 'Other Devices', icon: <Box size={18} />, devices: [] }
    };

    activeDevices.forEach(device => {
      const category = getDeviceCategory(device.state);
      groups[category].devices.push(device);
    });

    return Object.values(groups).filter(section => section.devices.length > 0);
  }, [devices, sortMode, roomIndex]);

  // "Lights on" / "Lights off" for a section. Bulbs only: not night lights, and not plugs (they
  // often run things that shouldn't be cut, like a fridge or the router), even a dimmer plug that
  // reports brightness. Undo puts the same lights back.
  const bulbsIn = (list: Array<{ name: string; state: DeviceState }>, state: 'ON' | 'OFF') =>
    list.filter(d => getDeviceCategory(d.state) === 'Lights' && d.state.power === undefined && d.state.energy === undefined
      && d.state.state === state)
      .map(d => (d.state.friendly_name as string | undefined) ?? d.name);
  const setLights = async (names: string[], on: boolean) => {
    const ok = await Promise.all(names.map(n => sendCommand(n, { state: on ? 'ON' : 'OFF' }, `turn ${on ? 'on' : 'off'} ${n}`)));
    return names.filter((_, i) => ok[i]);
  };
  const switchLights = async (names: string[], on: boolean, where: string) => {
    const done = await setLights(names, on);
    if (done.length) toast.success(`Turned ${on ? 'on' : 'off'} ${done.length} light${done.length === 1 ? '' : 's'}${where}`, {
      action: { label: 'Undo', onClick: () => { setLights(done, !on); } },
    });
  };
  const sectionAction = (section: DeviceSection) => {
    const off = bulbsIn(section.devices, 'OFF'), on = bulbsIn(section.devices, 'ON');
    if ((off.length === 0 && on.length === 0) || !section.title) return undefined;
    const where = section.id.startsWith('room-') && section.id !== 'room-none' ? ` in ${section.title}` : '';
    const btn = 'flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium text-neutral-300 bg-neutral-900 border border-neutral-800 hover:bg-neutral-800';
    return (
      <div className="flex items-center gap-1.5">
        {off.length > 0 && (
          <button onClick={() => switchLights(off, true, where)} className={btn} aria-label={`Turn on ${off.length} light${off.length === 1 ? '' : 's'}${where}`}>
            <Power size={13} /> <span className="sm:hidden">On</span><span className="hidden sm:inline">Lights on</span>
          </button>
        )}
        {on.length > 0 && (
          <button onClick={() => switchLights(on, false, where)} className={btn} aria-label={`Turn off ${on.length} light${on.length === 1 ? '' : 's'}${where}`}>
            <PowerOff size={13} /> <span className="sm:hidden">Off</span><span className="hidden sm:inline">Lights off</span>
          </button>
        )}
      </div>
    );
  };
  const deviceCount = Object.keys(devices).filter(k => k !== 'bridge').length;

  // Home shows devices, groups, or the rooms floor plan (once its own tab).
  const viewSwitch = (
    <div className="flex shrink-0 bg-neutral-900/50 p-1 rounded-xl border border-neutral-800" role="group" aria-label="Home view">
      {(['devices', 'groups', 'rooms'] as const).map(v => (
        <button key={v} onClick={() => setDashboardView(v)} aria-pressed={dashboardView === v}
          className={`px-1.5 sm:px-4 py-1.5 rounded-lg text-sm font-medium capitalize ${dashboardView === v ? 'bg-neutral-700 text-white' : 'text-neutral-400'}`}>{v}</button>
      ))}
    </div>
  );

  return (
    // The chat lives here, above the tabs, so a reply keeps coming while you look elsewhere.
    <AgentChatProvider visible={activeTab === 'agent'}>
    <div className="flex flex-col-reverse md:flex-row h-[100dvh] bg-neutral-950 text-neutral-100 font-sans overflow-hidden">
      
      {/* Decoupled High-Speed Modular Navigation System */}
      <Nav activeTab={activeTab} setActiveTab={setActiveTab} badges={{ routines: routineAlerts }} health={health} hidden={hiddenTabs} />

      {/* The top inset keeps tab headers out from under the iPhone's status bar (viewport-fit=cover):
          Rooms' header starts at the very top and showed up blurred under it. */}
      <main className="flex-1 min-h-0 flex flex-col overflow-hidden w-full relative pt-[env(safe-area-inset-top)]">
        <ConnectionBanner status={realtime} />

        {/* A crash inside one tab shows a message there instead of blanking the app.
            Keyed by tab, so switching tabs gives the broken one a fresh start. */}
        <ErrorBoundary key={activeTab} label={`${activeTab} tab`}>
        {activeTab === 'home' && dashboardView === 'rooms' && (
          // The floor plan needs the full height, so Rooms gets a slim bar with the switch instead of Home's header.
          <div className="flex-1 min-h-0 flex flex-col animate-in fade-in duration-300">
            <div className="flex items-center justify-end gap-2 px-4 py-2 border-b border-neutral-800 shrink-0">
              <div className="md:hidden mr-auto -ml-2"><HealthButton health={health} /></div>
              {viewSwitch}
            </div>
            <div className="flex-1 min-h-0">
              <ErrorBoundary label="rooms view"><RoomsView devices={devices} toggleDevice={toggleDevice} /></ErrorBoundary>
            </div>
          </div>
        )}
        {activeTab === 'home' && dashboardView !== 'rooms' && (
          // CHANGED: Moved the padding and scroll into the specific home container
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 md:p-10 animate-in fade-in duration-500">
            <header className="mb-8 flex flex-col md:flex-row md:justify-between md:items-center gap-4">
              <div className="min-w-0 space-y-1.5">
                <div className="flex items-center justify-between gap-3 min-w-0">
                  <h1 className="text-2xl font-medium tracking-tight truncate">Welcome back, {user?.username}</h1>
                  {/* Phones have no sidebar, so the hub status dot lives here. */}
                  <div className="md:hidden -mr-2"><HealthButton health={health} /></div>
                </div>
                <PresenceChip userId={user?.id} />
              </div>
              {/* One line on a phone: tighter padding there, and the add button says just "Add". */}
              <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
                {/* Grouping only applies to the device list; groups have their own order. */}
                {dashboardView === 'devices' && (
                  <label className="relative flex items-center">
                    <span className="sr-only">Group devices</span>
                    <select value={sortMode} onChange={(e) => setSortMode(e.target.value as typeof sortMode)}
                      className="appearance-none h-10 pl-2.5 sm:pl-3 pr-7 sm:pr-8 rounded-xl bg-neutral-900/50 border border-neutral-800 text-sm font-medium text-neutral-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
                      <option value="type">By type</option>
                      <option value="room">By room</option>
                      <option value="alphabetical">A–Z</option>
                    </select>
                    <ChevronDown size={16} className="absolute right-2 sm:right-2.5 text-neutral-500 pointer-events-none" />
                  </label>
                )}
                {viewSwitch}
                {/* Devices only; hidden rather than unmounted so a pairing window keeps announcing joins on Groups */}
                <div className={dashboardView === 'devices' ? 'contents' : 'hidden'}>
                  {can('devices') && <PairingButton devices={devices} permitJoin={permitJoin} />}
                </div>
              </div>
            </header>

            {dashboardView === 'devices' ? (
              <>
                <div className="w-full pb-6">
                  {loadState === 'loading' || (sortMode === 'room' && !roomIndex && deviceCount > 0) ? (
                    <div className={CARD_GRID[cardStyle]} aria-busy="true" aria-label="Loading devices">
                      {Array.from({ length: 6 }, (_, i) => (
                        <div key={i} className="h-[104px] rounded-2xl border border-neutral-800/60 bg-neutral-900/40 p-4 flex gap-4 animate-pulse">
                          <div className="size-11 rounded-xl bg-neutral-800" />
                          <div className="flex-1 space-y-2.5 pt-1">
                            <div className="h-3.5 w-2/3 rounded bg-neutral-800" />
                            <div className="h-3 w-1/3 rounded bg-neutral-800/70" />
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : loadState === 'error' && deviceCount === 0 ? (
                    <div className="max-w-md mx-auto mt-10 text-center space-y-3 p-6 rounded-2xl border border-neutral-800 bg-neutral-900/40">
                      <p className="text-neutral-200 font-medium">Couldn’t load your devices</p>
                      <p className="text-sm text-neutral-500">The hub didn’t answer. Check that it’s running and you’re connected.</p>
                      <button onClick={reloadDevices} className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-neutral-800 hover:bg-neutral-700 text-sm font-medium">
                        <RefreshCw size={15} /> Try again
                      </button>
                    </div>
                  ) : deviceCount === 0 ? (
                    <div className="max-w-md mx-auto mt-10 text-center space-y-3 p-6 rounded-2xl border border-dashed border-neutral-800">
                      <Plug size={28} className="mx-auto text-neutral-600" />
                      <p className="text-neutral-200 font-medium">No devices yet</p>
                      <p className="text-sm text-neutral-500">Tap <strong className="text-neutral-300">Add</strong> above, then put the device into pairing mode (often a long press, or switching it off and on a few times).</p>
                    </div>
                  ) : (
                    <>
                      {sortMode === 'room' && roomIndex && roomIndex.rooms.length === 0 && (
                        <p className="mb-6 text-sm text-neutral-500">No rooms yet. Draw them in the <button type="button" onClick={() => setDashboardView('rooms')} className="text-neutral-300 underline">Rooms</button> view and put devices in them.</p>
                      )}
                      {displaySections.map(section => (
                        <DeviceCategorySection key={section.id} {...section} action={sectionAction(section)} sendCommand={sendCommand} toggleDevice={toggleDevice} renameDevice={renameDevice} deleteDevice={deleteDevice} />
                      ))}
                    </>
                  )}
                </div>
              </>
            ) : (
              <GroupsView devices={devices} sendCommand={sendCommand} toggleDevice={toggleDevice} renameDevice={renameDevice} deleteDevice={deleteDevice} />
            )}
          </div>
        )}

        {activeTab === 'agent' && <AgentChat />}

        {activeTab === 'routines' && <RoutinesView devices={devices} />}

        {activeTab === 'health' && <HealthView />}

        {activeTab === 'todo' && <TodoView />}

        {activeTab === 'settings' && (
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 md:p-10">
            <SettingsView />
          </div>
        )}
        </ErrorBoundary>
      </main>
    </div>
    </AgentChatProvider>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppContent />
    </AuthProvider>
  );
}

function AppContent() {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading) return <div className="min-h-screen bg-neutral-950 flex items-center justify-center text-neutral-400 font-mono">Loading…</div>;
  return isAuthenticated ? <AuthenticatedDashboard /> : <LoginCard />;
}