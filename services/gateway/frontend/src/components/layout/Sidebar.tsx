// services/gateway/frontend/src/components/layout/Sidebar.tsx
import { useState } from 'react';
import { 
  Home, Sparkles, Workflow, Settings, HeartPulse, ListTodo,
  PanelLeftClose, PanelLeft, Map,
} from 'lucide-react';
import type { SystemHealth } from '../../hooks/useSystemHealth';
import { HealthDetails, HealthDot } from './HealthStatus';

interface SidebarProps {
  activeTab: 'home' | 'todo' | 'agent' | 'rooms' | 'routines' | 'health' | 'settings';
  setActiveTab: (tab: 'home' | 'todo' | 'agent' | 'rooms' | 'routines' | 'health' | 'settings') => void;
  badges?: Partial<Record<'home' | 'todo' | 'agent' | 'rooms' | 'routines' | 'health', number>>;
  /** A plain dot with its own label, e.g. a new reply from the assistant. */
  dots?: Partial<Record<'home' | 'todo' | 'agent' | 'rooms' | 'routines' | 'health', string>>;
  /** Tabs this account can't use (a member without the assistant or routines ability). */
  hidden?: readonly string[];
  health: SystemHealth;
}

export function Sidebar({ activeTab, setActiveTab, badges = {}, dots = {}, health, hidden = [] }: SidebarProps) {
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);

  const navItems = [
    { id: 'home', icon: Home, label: 'Home' },
    { id: 'todo', icon: ListTodo, label: 'To-do' },
    { id: 'agent', icon: Sparkles, label: 'Agent' },
    { id: 'rooms', icon: Map, label: 'Rooms' },
    { id: 'routines', icon: Workflow, label: 'Routines' },
    { id: 'health', icon: HeartPulse, label: 'Health' },
  ] as const;

  return (
    <nav className={`border-t md:border-t-0 md:border-r border-neutral-800 bg-neutral-950/80 backdrop-blur-md sticky bottom-0 md:top-0 z-40 md:h-screen shrink-0 flex md:flex-col p-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] md:p-4 justify-around md:justify-start gap-1 transition-all duration-300 ease-in-out ${isSidebarCollapsed ? 'md:w-20' : 'md:w-64'} w-full`}>
      
      {/* Brand Label & Control Header */}
      <div className={`hidden md:flex items-center mb-4 px-2 py-1 w-full ${isSidebarCollapsed ? 'justify-center' : 'justify-between'}`}>
        {!isSidebarCollapsed && (
          <h1 className="text-xl font-medium tracking-tight text-neutral-100 whitespace-nowrap overflow-hidden animate-in fade-in duration-300">
            Smart Home os
          </h1>
        )}
        <div className="flex items-center gap-3">
          {/* Hub status: hover on desktop. Phones get a tappable dot in the Home header. */}
          <div className="relative group flex items-center justify-center cursor-help" aria-label={`Hub status: ${health.title}`}>
            <HealthDot level={health.level} />
            <div className="absolute left-full ml-4 top-0 hidden group-hover:block bg-neutral-900/95 border border-neutral-800 text-neutral-200 p-4 rounded-xl shadow-2xl z-50 w-80 backdrop-blur-md text-left">
              <HealthDetails health={health} />
            </div>
          </div>

          <button 
            onClick={() => setIsSidebarCollapsed(!isSidebarCollapsed)} 
            className="p-1.5 text-neutral-500 hover:text-neutral-300 hover:bg-neutral-900 rounded-lg hidden md:block focus:outline-none focus:ring-0 outline-none"
          >
            {isSidebarCollapsed ? <PanelLeft size={18} /> : <PanelLeftClose size={18} />}
          </button>
        </div>
      </div>

      {/* Primary Navigation Tabs */}
      <div className="flex md:flex-col gap-1 flex-[4] min-w-0 md:flex-none md:w-full md:justify-start">
        {navItems.filter(({ id }) => !hidden.includes(id)).map(({ id, icon: Icon, label }) => {
          const isActive = activeTab === id;
          return (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={`group relative flex flex-col md:flex-row items-center gap-1 px-1 py-2 md:p-3 flex-1 min-w-0 md:flex-none md:w-full rounded-xl active:scale-[0.98] border focus:outline-none focus:ring-0 focus-visible:outline-none outline-none select-none ${
                isSidebarCollapsed ? 'justify-center md:px-3' : 'justify-center md:justify-start md:px-4 md:gap-3'
              } ${isActive ? 'bg-neutral-900 text-neutral-100 border-neutral-800' : 'bg-transparent text-text-neutral-500 border-transparent text-neutral-500 hover:bg-neutral-900/40 hover:text-neutral-300'}`}
            >
              <span className="relative">
                <Icon size={20} className={isActive ? 'text-blue-400' : ''} />
                {!!badges[id] && (
                  <span className="absolute -top-1.5 -right-2 min-w-4 h-4 px-1 rounded-full bg-red-500 text-white text-[10px] font-bold leading-4 text-center"
                    aria-label={`${badges[id]} routine problem${badges[id] === 1 ? '' : 's'}`}>
                    {badges[id]! > 9 ? '9+' : badges[id]}
                  </span>
                )}
                {!badges[id] && !!dots[id] && (
                  <span className="absolute -top-0.5 -right-1 size-2.5 rounded-full bg-blue-500 ring-2 ring-neutral-950" role="status" aria-label={dots[id]} />
                )}
              </span>
              <span className={`text-[10px] md:text-sm font-medium ${isSidebarCollapsed ? 'hidden md:hidden' : 'block'}`}>
                {label}
              </span>
              
              {isSidebarCollapsed && (
                <div className="hidden md:block absolute left-full ml-4 px-2.5 py-1.5 bg-neutral-900 text-neutral-200 text-xs font-medium rounded-lg opacity-0 group-hover:opacity-100 transition-opacity whitespace-nowrap z-50 border border-neutral-800 shadow-xl">
                  {label}
                </div>
              )}
            </button>
          );
        })}
      </div>

      {/* Settings Tab Anchored Natively at Bottom Layer */}
      <div className="md:mt-auto space-y-1 flex flex-1 min-w-0 md:flex-none md:w-full md:flex-col">
        {(() => {
          const isActive = activeTab === 'settings';
          return (
            <button
              onClick={() => setActiveTab('settings')}
              className={`group relative flex flex-col md:flex-row items-center gap-1 px-1 py-2 md:p-3 flex-1 min-w-0 md:flex-none md:w-full rounded-xl active:scale-[0.98] border focus:outline-none focus:ring-0 focus-visible:outline-none outline-none select-none ${
                isSidebarCollapsed ? 'justify-center md:px-3' : 'justify-center md:justify-start md:px-4 md:gap-3'
              } ${isActive ? 'bg-neutral-900 text-neutral-100 border-neutral-800' : 'bg-transparent text-text-neutral-500 border-transparent text-neutral-500 hover:bg-neutral-900/40 hover:text-neutral-300'}`}
            >
              <Settings size={20} className={isActive ? 'text-blue-400' : ''} />
              <span className={`text-[10px] md:text-sm font-medium ${isSidebarCollapsed ? 'hidden md:hidden' : 'block'}`}>
                Settings
              </span>
              {isSidebarCollapsed && (
                <div className="hidden md:block absolute left-full ml-4 px-2.5 py-1.5 bg-neutral-900 text-neutral-200 text-xs font-medium rounded-lg opacity-0 group-hover:opacity-100 transition-opacity whitespace-nowrap z-50 border border-neutral-800 shadow-xl">
                  Settings
                </div>
              )}
            </button>
          );
        })()}
      </div>

    </nav>
  );
}