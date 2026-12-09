import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { ArrowLeft, Settings2 } from 'lucide-react';
import { getJSON, HEALTH_CHANGED, localISODate, type Profile, type TodayStatus } from './api';
import { TodayView } from './TodayView';
import { WorkoutsView } from './WorkoutsView';
import { WorkoutLogger } from './WorkoutLogger';
import { JournalView } from './JournalView';
import { TrendsView } from './TrendsView';
import { PhotosView } from './PhotosView';
import { HealthSettings } from './HealthSettings';
import { RecapView } from './RecapView';
import { MusclesView } from './MusclesView';
import { FitnessTestView } from './Cardio';

/** Links: #health, #health/workouts, #health/workouts/new, #health/workouts/test (fitness test), #health/journal[/<date>], #health/trends,
 *  #health/muscles, #health/photos, #health/settings[/reminders], #health/recap[/<monday>]. */
const PARTS = [['today', 'Today'], ['workouts', 'Workouts'], ['muscles', 'Muscles'], ['journal', 'Journal'], ['trends', 'Trends'], ['photos', 'Photos']] as const;

function subscribeHash(l: () => void) {
  window.addEventListener('hashchange', l);
  return () => window.removeEventListener('hashchange', l);
}
const readHash = () => window.location.hash.replace(/^#health\/?/, '');

export function HealthView() {
  const path = useSyncExternalStore(subscribeHash, readHash);
  const [part, sub] = [path.split('/')[0] || 'today', path.split('/').slice(1).join('/')];
  const go = useCallback((p: string) => { window.location.hash = p ? `health/${p}` : 'health'; }, []);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [today, setToday] = useState(localISODate());
  const hasDraft = useSyncExternalStore(subscribeHash, () => !!localStorage.getItem('health-workout-draft'));

  useEffect(() => {
    let alive = true;
    const load = async () => {
      const [p, t] = await Promise.all([
        getJSON<Profile>('/api/health/profile', 'load your health profile'),
        getJSON<TodayStatus>('/api/health/today?days=1', 'load today'),
      ]);
      if (!alive) return;
      if (p) setProfile(p);
      if (t) setToday(t.date);  // the home's date, which may differ from this device's
    };
    void load();
    window.addEventListener(HEALTH_CHANGED, load);
    return () => { alive = false; window.removeEventListener(HEALTH_CHANGED, load); };
  }, []);

  const inTest = part === 'workouts' && sub === 'test';
  const inLogger = (part === 'workouts' && sub === 'new') || inTest;
  const inSettings = part === 'settings';
  const inRecap = part === 'recap';
  const goal = profile?.goals.journal_words ?? 250;

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6 md:p-10 animate-in fade-in duration-500">
      <div className="w-full">
        <header className="mb-4 flex items-center justify-between gap-3">
          {inLogger || inSettings || inRecap ? (
            <div className="flex items-center gap-1 -ml-2 min-w-0">
              <button type="button" aria-label="Back" onClick={() => go(inLogger ? 'workouts' : '')}
                className="size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900"><ArrowLeft size={20} /></button>
              <h1 className="text-2xl font-medium tracking-tight truncate">{inTest ? 'Fitness test' : inLogger ? 'Workout' : inRecap ? 'Weekly recap' : 'Health settings'}</h1>
            </div>
          ) : <h1 className="text-2xl font-medium tracking-tight">Health</h1>}
          {!inSettings && !inLogger && !inRecap && (
            <button type="button" aria-label="Health settings" onClick={() => go('settings')}
              className="size-11 shrink-0 flex items-center justify-center rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-900"><Settings2 size={20} /></button>
          )}
        </header>

        {!inLogger && !inSettings && !inRecap && (
          <nav className="mb-4 -mx-4 px-4 sm:mx-0 sm:px-0 overflow-x-auto" aria-label="Health sections">
            <div className="flex gap-1.5 w-max sm:w-auto">
              {PARTS.map(([key, text]) => (
                <button key={key} type="button" onClick={() => go(key === 'today' ? '' : key)} aria-current={part === key ? 'page' : undefined}
                  className={`min-h-9 px-3.5 rounded-full text-sm whitespace-nowrap transition-colors ${part === key
                    ? 'bg-neutral-100 text-neutral-900 font-medium' : 'bg-neutral-900 border border-neutral-800 text-neutral-400 hover:text-neutral-200'}`}>
                  {text}
                </button>
              ))}
            </div>
          </nav>
        )}

        {part === 'today' && <TodayView profile={profile} go={go} />}
        {inTest && <FitnessTestView onClose={() => go('workouts')} />}
        {part === 'workouts' && !inTest && (inLogger ? <WorkoutLogger onClose={() => go('workouts')} /> : <WorkoutsView today={today} go={go} hasDraft={hasDraft} />)}
        {part === 'journal' && <JournalView key={sub || today} today={today} day={/^\d{4}-\d{2}-\d{2}$/.test(sub) && sub <= today ? sub : today} goal={goal} go={go} />}
        {part === 'trends' && <TrendsView today={today} profile={profile} />}
        {part === 'muscles' && <MusclesView />}
        {part === 'photos' && <PhotosView />}
        {inRecap && <RecapView key={sub} week={/^\d{4}-\d{2}-\d{2}$/.test(sub) ? sub : null} go={go} />}
        {inSettings && (profile ? <HealthSettings key={String(profile.exists)} profile={profile} onProfile={setProfile} /> : null)}
      </div>
    </div>
  );
}
