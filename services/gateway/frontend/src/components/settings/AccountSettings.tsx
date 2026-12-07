import { useState, useEffect } from 'react';
import { useAuth } from '../../context/AuthContext';
import { ConfirmDialog } from '../ui/dialog';
import { toast } from 'sonner';
import { request } from '../../lib/api';
import { setTempUnit, useTempUnit } from '../../lib/tempUnit';
import { setCardStyle, useCardStyle } from '../../lib/cardStyle';
import { setHealthEnabled, useHealthEnabled } from '../../lib/health';
import { setTodoEnabled, useTodoEnabled } from '../../lib/todo';
import { setUnits, useUnits } from '../../lib/units';

/** Per-user units, in one card. Temperature (lib/tempUnit): device cards, the routine editor,
 *  device settings, the assistant and notifications with live values follow it; devices
 *  themselves always report °C. Weight and distance (lib/units): what Health shows and takes. */
function UnitsCard() {
  const temp = useTempUnit();
  const units = useUnits();
  const choice = (label: string, options: readonly (readonly [string, string])[], current: string, pick: (v: string) => void) => (
    <div className="flex items-center justify-between gap-4">
      <p className="text-sm text-neutral-300">{label}</p>
      <div className="flex gap-2" role="radiogroup" aria-label={`${label} unit`}>
        {options.map(([value, text]) => (
          <button key={value} type="button" role="radio" aria-checked={current === value}
            onClick={() => current !== value && pick(value)}
            className={`min-w-14 min-h-10 px-4 py-2 text-xs font-medium rounded-lg transition-colors ${current === value
              ? 'bg-blue-600 text-white' : 'bg-neutral-800 hover:bg-neutral-700 text-neutral-300'}`}>
            {text}
          </button>
        ))}
      </div>
    </div>
  );
  return (
    <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl space-y-4">
      <div>
        <h2 className="text-base font-medium text-neutral-200">Units</h2>
        <p className="text-xs text-neutral-500 mt-0.5">How things are shown to you: in the app, by the assistant and in notifications.</p>
      </div>
      <div className="space-y-3">
        {choice('Temperature', [['F', '°F'], ['C', '°C']] as const, temp, v => setTempUnit(v as 'F' | 'C'))}
        {choice('Weight', [['lb', 'lb'], ['kg', 'kg']] as const, units.weight, v => setUnits({ weight: v } as Partial<typeof units>))}
        {choice('Distance', [['mi', 'mi'], ['km', 'km']] as const, units.distance, v => setUnits({ distance: v } as Partial<typeof units>))}
      </div>
    </div>
  );
}

/** Per-user look of the device cards (lib/cardStyle). */
function CardStyleCard() {
  const style = useCardStyle();
  return (
    <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
      <div>
        <h2 className="text-base font-medium text-neutral-200">Device cards</h2>
        <p className="text-xs text-neutral-500 mt-0.5">
          Quiet tiles are small, with a light’s warmth and colour behind its dot. Full cards show every control.
        </p>
      </div>
      <div className="flex flex-wrap gap-2 self-start sm:self-center sm:shrink-0" role="radiogroup" aria-label="Device card style">
        {([['tile', 'Quiet tiles'], ['full', 'Full cards']] as const).map(([value, label]) => (
          <button key={value} type="button" role="radio" aria-checked={style === value} onClick={() => style !== value && setCardStyle(value)}
            className={`min-h-10 px-4 py-2 text-xs font-medium rounded-lg transition-colors ${style === value
              ? 'bg-blue-600 text-white' : 'bg-neutral-800 hover:bg-neutral-700 text-neutral-300'}`}>
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** An On/Off card for a per-person feature that adds a tab (Health, To-do). Off by default. */
function FeatureCard({ title, text, on, set }: { title: string; text: string; on: boolean | null; set: (v: boolean) => unknown }) {
  return (
    <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
      <div>
        <h2 className="text-base font-medium text-neutral-200">{title}</h2>
        <p className="text-xs text-neutral-500 mt-0.5">{text}</p>
      </div>
      <div className="flex gap-2 self-start sm:self-center sm:shrink-0" role="radiogroup" aria-label={title}>
        {([[true, 'On'], [false, 'Off']] as const).map(([value, label]) => (
          <button key={label} type="button" role="radio" aria-checked={on === value} disabled={on === null}
            onClick={() => on !== value && set(value)}
            className={`min-w-14 min-h-10 px-4 py-2 text-xs font-medium rounded-lg transition-colors disabled:opacity-50 ${on === value
              ? 'bg-blue-600 text-white' : 'bg-neutral-800 hover:bg-neutral-700 text-neutral-300'}`}>
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

export function AccountSettings() {
  const { user, logout, authenticatedFetch, refreshUser } = useAuth();
  const healthOn = useHealthEnabled();
  const todoOn = useTodoEnabled();
  
  // Profile State
  const [username, setUsername] = useState(user?.username || '');
  const [newPassword, setNewPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [isEditing, setIsEditing] = useState(false);

  // Modal States
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [showSignOutOthers, setShowSignOutOthers] = useState(false);

  useEffect(() => {
    if (user?.username) {
      setUsername(user.username);
    }
  }, [user]);

  const handleSaveProfile = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!username.trim()) {
      toast.error('Username can’t be blank.');
      return;
    }
    setSaving(true);
    const ok = await request('save your account', () => authenticatedFetch('/api/auth/me', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: username.trim(),
        ...(newPassword ? { password: newPassword } : {})
      }),
    }));
    setSaving(false);
    if (!ok) return;
    toast.success(newPassword ? 'Username and password saved' : 'Account saved');
    setNewPassword('');
    setIsEditing(false); // Drop back to static view on success
    await refreshUser(); // Pull the new username into AuthContext (header, settings view)
  };

  const handleCancelEdit = () => {
    setUsername(user?.username || ''); // Revert unsaved changes
    setNewPassword('');
    setIsEditing(false);
  };

  // Every other browser has to log in again; this one gets a new cookie.
  const handleSignOutOthers = async () => {
    const ok = await request('sign out your other devices', () => authenticatedFetch('/api/auth/sign-out-others', { method: 'POST' }));
    if (!ok) throw new Error('not signed out');
    toast.success('Signed out everywhere else');
  };

  // Throwing keeps the confirm dialog open after a failure (the toast says why).
  const handleDeleteAccount = async () => {
    const ok = await request('delete your account', () => authenticatedFetch('/api/auth/me', { method: 'DELETE' }));
    if (!ok) throw new Error('not deleted');
    logout();
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      
      {/* Dynamic Profile Section */}
      {!isEditing ? (
        <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h2 className="text-base font-medium text-neutral-200">Account Details</h2>
            <div className="mt-2 space-y-1">
              <p className="text-xs text-neutral-500 uppercase tracking-wider font-semibold">Username</p>
              <p className="text-sm text-neutral-300">{user?.username}</p>
            </div>
            <div className="mt-3 space-y-1">
              <p className="text-xs text-neutral-500 uppercase tracking-wider font-semibold">Password</p>
              <p className="text-sm text-neutral-300">••••••••</p>
            </div>
          </div>
          <button 
            onClick={() => setIsEditing(true)} 
            className="px-4 py-2 bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-xs font-medium rounded-lg transition-colors active:scale-[0.99] self-start sm:self-center"
          >
            Edit
          </button>
        </div>
      ) : (
        <form onSubmit={handleSaveProfile} className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl space-y-4">
          <h2 className="text-base font-medium text-neutral-200">Edit account</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-neutral-500 uppercase tracking-wider mb-2">Username</label>
              <input 
                type="text" 
                value={username} 
                onChange={(e) => setUsername(e.target.value)}
                className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-sm text-neutral-100 focus:outline-none focus:border-neutral-600 transition-colors" 
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-neutral-500 uppercase tracking-wider mb-2">New password (leave blank to keep)</label>
              <input 
                type="password" 
                placeholder="••••••••" 
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-sm text-neutral-100 focus:outline-none focus:border-neutral-600 transition-colors" 
              />
            </div>
          </div>

          <div className="flex gap-3 pt-2">
            <button type="submit" disabled={saving} className="px-4 py-2 bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-xs font-medium rounded-lg transition-colors active:scale-[0.99] disabled:opacity-50">
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button type="button" onClick={handleCancelEdit} className="px-4 py-2 bg-transparent hover:bg-neutral-800/50 text-neutral-400 text-xs font-medium rounded-lg transition-colors">
              Cancel
            </button>
          </div>
        </form>
      )}

      <UnitsCard />

      <CardStyleCard />

      <FeatureCard title="Health" on={healthOn} set={setHealthEnabled}
        text="Adds the Health tab: weigh-ins, steps, workouts, journal and more, private to you. Turning it off keeps what’s saved, but nothing new is added." />
      <FeatureCard title="To-do list" on={todoOn} set={setTodoEnabled}
        text="Adds the To-do tab: a running list, private to you, ranked so the most important thing comes first. Turning it off keeps your list and pauses its reminders." />

      {/* Disconnect Session */}
      <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-base font-medium text-neutral-200">Log out</h2>
          <p className="text-xs text-neutral-500 mt-0.5">
            Sign out on this device, or on every other one (a lost phone, a browser you’ve stopped using). Changing your password signs out the others too.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 self-start sm:self-center sm:shrink-0">
          <button
            onClick={() => setShowSignOutOthers(true)}
            className="px-4 py-2 bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-xs font-medium rounded-lg transition-colors active:scale-[0.99]"
          >
            Other devices
          </button>
          <button
            onClick={logout}
            className="px-4 py-2 bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-xs font-medium rounded-lg transition-colors active:scale-[0.99]"
          >
            Log Out
          </button>
        </div>
      </div>

      {/* Danger Zone: Delete Account */}
      <div className="bg-red-950/10 border border-red-900/30 p-6 rounded-xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-base font-medium text-red-400">Danger Zone</h2>
          <p className="text-xs text-neutral-500 mt-0.5">Delete your account, settings, calendar and linked accounts (Spotify, API key). This can’t be undone.</p>
        </div>
        <button 
          onClick={() => setShowDeleteConfirm(true)} 
          className="px-4 py-2 bg-red-950/40 hover:bg-red-900/50 text-red-400 border border-red-900/50 text-xs font-medium rounded-lg transition-colors active:scale-[0.99]"
        >
          Delete Account
        </button>
      </div>

      <ConfirmDialog
        open={showSignOutOthers}
        onOpenChange={setShowSignOutOthers}
        title="Sign out your other devices?"
        description="Every other browser and the home-screen app on your other devices will have to log in again. API tokens and calendar passwords keep working (revoke them in Settings → Connections)."
        confirmLabel="Sign out others"
        busyLabel="Signing out…"
        onConfirm={handleSignOutOthers}
      />

      <ConfirmDialog
        open={showDeleteConfirm}
        onOpenChange={setShowDeleteConfirm}
        title="Delete your account?"
        description={<>This <span className="font-semibold text-red-400">can’t be undone</span>. Your settings, saved API key and Spotify link will be deleted.</>}
        confirmLabel="Delete account"
        busyLabel="Deleting…"
        destructive
        onConfirm={handleDeleteAccount}
      />
    </div>
  );
}