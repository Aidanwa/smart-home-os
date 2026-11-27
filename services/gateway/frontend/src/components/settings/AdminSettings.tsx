import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronDown, KeyRound, Loader2, Plus, Search, ShieldCheck, Trash2, UserRound } from 'lucide-react';
import { toast } from 'sonner';
import { useAuth, type Permission } from '../../context/AuthContext';
import { request } from '../../lib/api';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';

/** Settings → Admin (admins only): accounts, roles, member abilities and device access.
 *  The server enforces all of it (services/gateway/core/access.py, api/admin_routes.py). */

type Level = 'none' | 'view' | 'control';
interface Grant { scope: string; level: Exclude<Level, 'none'> }
interface Account {
  id: string;
  username: string;
  role: 'admin' | 'member';
  is_active: boolean;
  created_at: string | null;
  permissions: Record<Permission, boolean>;
  grants: Grant[];
  routine_count: number;
}
interface Room { id: string; name: string; floor: number }
interface Device { ieee: string; name: string; room: string | null }

const PERMS: { key: Permission; label: string; hint: string }[] = [
  { key: 'routines', label: 'Routines and day curves', hint: 'Create and edit their own routines, and day curves for lights they control.' },
  { key: 'assistant', label: 'Assistant', hint: 'The Agent tab, voice, and “Ask the agent” routine steps.' },
  { key: 'devices', label: 'Manage devices', hint: 'Pair, rename and remove devices, update firmware, and edit groups.' },
  { key: 'home', label: 'Rooms and home profile', hint: 'Edit the floor plan, place devices, and change the home address.' },
];
const RANK: Record<Level, number> = { none: 0, view: 1, control: 2 };

const card = 'bg-neutral-900/40 border border-neutral-800 p-4 sm:p-6 rounded-xl';
const input = 'w-full min-w-0 min-h-11 bg-neutral-950 border border-neutral-800 rounded-lg px-3 text-base sm:text-sm text-neutral-200 placeholder:text-neutral-600 focus:outline-none focus:border-blue-500';
const btn = 'flex items-center justify-center gap-1.5 text-sm px-4 min-h-11 rounded-lg font-medium transition-colors shrink-0 disabled:opacity-50';

function LevelPicker({ value, onChange, label }: { value: Level; onChange: (l: Level) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex shrink-0 rounded-lg border border-neutral-800 bg-neutral-950 p-0.5">
      {(['none', 'view', 'control'] as Level[]).map(l => (
        <button key={l} type="button" role="radio" aria-checked={value === l} onClick={() => onChange(l)}
          className={`min-h-10 px-2.5 sm:px-3 rounded-md text-xs font-medium capitalize transition-colors ${value === l
            ? l === 'none' ? 'bg-neutral-800 text-neutral-200' : 'bg-blue-600 text-white'
            : 'text-neutral-500 hover:text-neutral-300'}`}>
          {l === 'none' ? 'None' : l}
        </button>
      ))}
    </div>
  );
}

function Toggle({ checked, onChange, label, hint, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint: string; disabled?: boolean }) {
  return (
    <label className={`flex items-start gap-3 py-2 ${disabled ? 'opacity-50' : 'cursor-pointer'}`}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={e => onChange(e.target.checked)}
        className="mt-0.5 size-5 shrink-0 accent-blue-500" />
      <span className="min-w-0">
        <span className="block text-sm text-neutral-200">{label}</span>
        <span className="block text-xs text-neutral-500 leading-relaxed">{hint}</span>
      </span>
    </label>
  );
}

function errorText(data: unknown, fallback: string): string {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(d => (d as { msg?: string }).msg).filter(Boolean).join(', ') || fallback;
  return fallback;
}

// ------------------------------------------------------------------ new account

function NewAccountDialog({ open, onOpenChange, onCreated }: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (a: Account) => void }) {
  const { authenticatedFetch } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'member' | 'admin'>('member');
  const [busy, setBusy] = useState(false);
  const [fieldError, setFieldError] = useState('');

  const submit = async () => {
    if (username.trim().length < 3) { setFieldError('Usernames need at least 3 characters.'); return; }
    if (password.length < 8) { setFieldError('Passwords need at least 8 characters.'); return; }
    setBusy(true);
    setFieldError('');
    try {
      const res = await authenticatedFetch('/api/admin/users', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username.trim(), password, role }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) { setFieldError(errorText(data, 'Couldn’t create the account.')); return; }
      toast.success(`Created ${data.username}`, { description: role === 'member' ? 'Now choose what they can use.' : undefined });
      onCreated(data as Account);
      onOpenChange(false);
    } catch {
      setFieldError('Can’t reach the hub. Check your connection.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={o => !busy && onOpenChange(o)}>
      <DialogContent className="flex flex-col gap-5">
        <div>
          <DialogTitle>New account</DialogTitle>
          <DialogDescription>Give them the username and starting password. They can change the password in Settings → Account.</DialogDescription>
        </div>
        <form className="flex flex-col gap-4" onSubmit={e => { e.preventDefault(); submit(); }}>
          <label className="flex flex-col gap-1.5">
            <span className="text-xs text-neutral-400">Username</span>
            <input value={username} onChange={e => setUsername(e.target.value)} maxLength={50} autoComplete="off" autoFocus className={input} />
          </label>
          <label className="flex flex-col gap-1.5">
            <span className="text-xs text-neutral-400">Starting password</span>
            <input value={password} onChange={e => setPassword(e.target.value)} type="text" autoComplete="new-password" className={input} />
          </label>
          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-neutral-400">Account type</span>
            <div className="flex gap-2">
              {(['member', 'admin'] as const).map(r => (
                <button key={r} type="button" onClick={() => setRole(r)} aria-pressed={role === r}
                  className={`${btn} flex-1 border ${role === r ? 'border-blue-500 bg-blue-600/15 text-blue-200' : 'border-neutral-800 bg-neutral-950 text-neutral-400'}`}>
                  {r === 'admin' ? 'Admin' : 'Member'}
                </button>
              ))}
            </div>
            <span className="text-xs text-neutral-500">{role === 'admin' ? 'Can do everything, including managing accounts.' : 'Starts with no devices and no abilities; you choose them next.'}</span>
          </div>
          {fieldError && <p className="text-xs text-red-400">{fieldError}</p>}
          <div className="flex gap-3 pt-1">
            <button type="button" onClick={() => onOpenChange(false)} disabled={busy} className={dialogButton.cancel}>Cancel</button>
            <button type="submit" disabled={busy} className={dialogButton.primary}>{busy ? 'Creating…' : 'Create account'}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ reset password

function PasswordDialog({ account, onClose }: { account: Account | null; onClose: () => void }) {
  const { authenticatedFetch } = useAuth();
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [fieldError, setFieldError] = useState('');

  const submit = async () => {
    if (!account) return;
    if (password.length < 8) { setFieldError('Passwords need at least 8 characters.'); return; }
    setBusy(true);
    const ok = await request(`set ${account.username}’s password`, () => authenticatedFetch(`/api/admin/users/${account.id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password }),
    }));
    setBusy(false);
    if (ok) { toast.success(`New password set for ${account.username}`); onClose(); }
  };

  return (
    <Dialog open={account !== null} onOpenChange={o => !o && !busy && onClose()}>
      <DialogContent className="flex flex-col gap-5">
        <div>
          <DialogTitle>New password for {account?.username}</DialogTitle>
          <DialogDescription>They stay signed in where they already are. Tell them the new password.</DialogDescription>
        </div>
        <form className="flex flex-col gap-4" onSubmit={e => { e.preventDefault(); submit(); }}>
          <input value={password} onChange={e => setPassword(e.target.value)} type="text" autoComplete="new-password" autoFocus aria-label="New password" className={input} />
          {fieldError && <p className="text-xs text-red-400">{fieldError}</p>}
          <div className="flex gap-3">
            <button type="button" onClick={onClose} disabled={busy} className={dialogButton.cancel}>Cancel</button>
            <button type="submit" disabled={busy} className={dialogButton.primary}>{busy ? 'Saving…' : 'Set password'}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ one account

function AccountEditor({ account, isSelf, rooms, devices, people, onSaved, onDeleted }: {
  account: Account; isSelf: boolean; rooms: Room[]; devices: Device[];
  /** The other accounts, for "who's home" visibility. */
  people: { id: string; username: string }[];
  onSaved: (a: Account) => void; onDeleted: () => void;
}) {
  const { authenticatedFetch, refreshUser } = useAuth();
  const [role, setRole] = useState(account.role);
  const [perms, setPerms] = useState(account.permissions);
  const [grants, setGrants] = useState<Record<string, Level>>(() => Object.fromEntries(account.grants.map(g => [g.scope, g.level])));
  const [query, setQuery] = useState('');
  const [saving, setSaving] = useState(false);
  const [pwFor, setPwFor] = useState<Account | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [confirmDisable, setConfirmDisable] = useState(false);

  const level = (scope: string): Level => grants[scope] ?? 'none';
  const setLevel = (scope: string, l: Level) => setGrants(prev => {
    const next = { ...prev };
    if (l === 'none') delete next[scope]; else next[scope] = l;
    return next;
  });

  // What a device gets from "All devices" or its room, to explain the per-device pickers.
  const inherited = (d: Device): { level: Level; from: string } => {
    const all = level('all');
    const room = d.room ? level(`room:${d.room}`) : 'none';
    if (RANK[room] > RANK[all]) return { level: room, from: rooms.find(r => r.id === d.room)?.name ?? 'its room' };
    return { level: all, from: 'All devices' };
  };

  const sortedGrants = Object.fromEntries(Object.entries(grants).sort(([a], [b]) => a.localeCompare(b)));
  const originalGrants = useMemo(() => Object.fromEntries(
    account.grants.map(g => [g.scope, g.level] as const).sort(([a], [b]) => a.localeCompare(b))), [account]);
  const dirty = role !== account.role
    || JSON.stringify(perms) !== JSON.stringify(account.permissions)
    || JSON.stringify(sortedGrants) !== JSON.stringify(originalGrants);

  const save = async () => {
    setSaving(true);
    try {
      let latest: Account | null = null;
      if (role !== account.role || JSON.stringify(perms) !== JSON.stringify(account.permissions)) {
        let res: Response | undefined;
        const ok = await request(`save ${account.username}`, async () => (res = await authenticatedFetch(`/api/admin/users/${account.id}`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role, permissions: perms }),
        })));
        if (!ok || !res) return;
        latest = await res.json();
      }
      if (JSON.stringify(sortedGrants) !== JSON.stringify(originalGrants)) {
        let res: Response | undefined;
        const body = { grants: Object.entries(grants).map(([scope, l]) => ({ scope, level: l })) };
        const ok = await request(`save ${account.username}’s device access`, async () => (res = await authenticatedFetch(`/api/admin/users/${account.id}/access`, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        })));
        if (!ok || !res) { if (latest) onSaved(latest); return; }
        latest = await res.json();
      }
      if (latest) onSaved(latest);
      toast.success(`Saved ${account.username}`);
      if (isSelf) refreshUser();
    } finally {
      setSaving(false);
    }
  };

  const setActive = async (active: boolean) => {
    let res: Response | undefined;
    const ok = await request(active ? `enable ${account.username}` : `disable ${account.username}`, async () =>
      (res = await authenticatedFetch(`/api/admin/users/${account.id}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ is_active: active }),
      })));
    if (!ok || !res) throw new Error('not changed');
    onSaved(await res.json());
    toast.success(active ? `${account.username} can sign in again` : `${account.username} is disabled`);
  };

  const remove = async () => {
    const ok = await request(`delete ${account.username}`, () => authenticatedFetch(`/api/admin/users/${account.id}`, { method: 'DELETE' }));
    if (!ok) throw new Error('not deleted');
    toast.success(`Deleted ${account.username}`);
    onDeleted();
  };

  const q = query.trim().toLowerCase();
  const shownDevices = devices.filter(d => !q || d.name.toLowerCase().includes(q)
    || (d.room && rooms.find(r => r.id === d.room)?.name.toLowerCase().includes(q)));
  const roomName = (id: string | null) => (id ? rooms.find(r => r.id === id)?.name : null) ?? 'Not in a room';

  return (
    <div className="space-y-6 pt-4 border-t border-neutral-800">
      {/* Role */}
      <div className="space-y-2">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Account type</h4>
        <div className="flex gap-2">
          {(['member', 'admin'] as const).map(r => (
            <button key={r} type="button" onClick={() => setRole(r)} aria-pressed={role === r}
              className={`${btn} flex-1 border ${role === r ? 'border-blue-500 bg-blue-600/15 text-blue-200' : 'border-neutral-800 bg-neutral-950 text-neutral-400'}`}>
              {r === 'admin' ? 'Admin' : 'Member'}
            </button>
          ))}
        </div>
        {role === 'admin' && <p className="text-xs text-neutral-500">Admins can use every device and do everything, including managing accounts.</p>}
      </div>

      {role === 'member' && (
        <>
          {/* Abilities */}
          <div className="space-y-1">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Can</h4>
            {PERMS.map(p => (
              <Toggle key={p.key} label={p.label} hint={p.hint} checked={!!perms[p.key]}
                onChange={v => setPerms(prev => ({ ...prev, [p.key]: v }))} />
            ))}
          </div>

          {/* Who's home: presence:all or presence:<user id> grants (core/access.py) */}
          {people.length > 0 && (() => {
            const mode = level('presence:all') !== 'none' ? 'all'
              : people.some(o => level(`presence:${o.id}`) !== 'none') ? 'some' : 'none';
            const setMode = (m: 'all' | 'some' | 'none') => setGrants(prev => {
              const next = Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith('presence:')));
              if (m === 'all') next['presence:all'] = 'view';
              if (m === 'some') for (const o of people) next[`presence:${o.id}`] = 'view';
              return next;
            });
            return (
              <div className="space-y-2">
                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Who’s home</h4>
                  <p className="text-xs text-neutral-500 mt-1 leading-relaxed">
                    Whose home/away status they can see, including in routines and the assistant. They always see their own.
                    “Someone is home” and “Everyone is home” need everyone.
                  </p>
                </div>
                <div className="flex gap-2">
                  {(['all', 'some', 'none'] as const).map(m => (
                    <button key={m} type="button" onClick={() => setMode(m)} aria-pressed={mode === m}
                      className={`${btn} flex-1 px-2 border ${mode === m ? 'border-blue-500 bg-blue-600/15 text-blue-200' : 'border-neutral-800 bg-neutral-950 text-neutral-400'}`}>
                      {m === 'all' ? 'Everyone' : m === 'some' ? 'Some people' : 'Nobody'}
                    </button>
                  ))}
                </div>
                {mode === 'some' && (
                  <div className="p-3 bg-neutral-950 border border-neutral-800/80 rounded-xl">
                    {people.map(o => (
                      <label key={o.id} className="flex items-center gap-3 min-h-11 cursor-pointer">
                        <input type="checkbox" className="size-5 shrink-0 accent-blue-500"
                          checked={level(`presence:${o.id}`) !== 'none'}
                          onChange={e => setLevel(`presence:${o.id}`, e.target.checked ? 'view' : 'none')} />
                        <span className="text-sm text-neutral-200 truncate">{o.username}</span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            );
          })()}

          {/* Device access */}
          <div className="space-y-4">
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Devices</h4>
              <p className="text-xs text-neutral-500 mt-1 leading-relaxed">
                View shows a device and its readings; Control also lets them switch it and change its settings. Anything they don’t get is hidden from them,
                the assistant included. A room covers whatever is placed in it, now and later.
              </p>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 bg-neutral-950 border border-neutral-800/80 rounded-xl">
              <span className="text-sm text-neutral-200">All devices</span>
              <LevelPicker label="All devices" value={level('all')} onChange={l => setLevel('all', l)} />
            </div>

            {rooms.length > 0 && (
              <div className="space-y-2">
                <h5 className="text-xs text-neutral-400">By room</h5>
                <ul className="space-y-2">
                  {rooms.map(r => (
                    <li key={r.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 bg-neutral-950 border border-neutral-800/80 rounded-xl">
                      <span className="text-sm text-neutral-200 truncate min-w-0">{r.name}</span>
                      <LevelPicker label={r.name} value={level(`room:${r.id}`)} onChange={l => setLevel(`room:${r.id}`, l)} />
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="space-y-2">
              <h5 className="text-xs text-neutral-400">Individual devices</h5>
              <div className="relative">
                <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-neutral-600 pointer-events-none" />
                <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a device or room" aria-label="Find a device"
                  className={`${input} pl-9`} />
              </div>
              <ul className="space-y-2">
                {shownDevices.map(d => {
                  const inh = inherited(d);
                  const own = level(`device:${d.ieee}`);
                  return (
                    <li key={d.ieee} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 bg-neutral-950 border border-neutral-800/80 rounded-xl">
                      <div className="min-w-0">
                        <p className="text-sm text-neutral-200 truncate">{d.name}</p>
                        <p className="text-xs text-neutral-500 truncate">
                          {roomName(d.room)}
                          {RANK[inh.level] > RANK[own] && ` · ${inh.level === 'control' ? 'Control' : 'View'} from ${inh.from}`}
                        </p>
                      </div>
                      <LevelPicker label={d.name} value={own} onChange={l => setLevel(`device:${d.ieee}`, l)} />
                    </li>
                  );
                })}
                {shownDevices.length === 0 && <li className="text-xs text-neutral-500 px-1">No devices match.</li>}
              </ul>
            </div>
          </div>
        </>
      )}

      <div className="flex flex-col sm:flex-row gap-2">
        <button type="button" onClick={save} disabled={!dirty || saving} className={`${btn} sm:flex-1 bg-blue-600 hover:bg-blue-500 text-white`}>
          {saving && <Loader2 size={15} className="animate-spin" />} {dirty ? 'Save changes' : 'Saved'}
        </button>
        <button type="button" onClick={() => setPwFor(account)} className={`${btn} bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-300`}>
          <KeyRound size={15} /> Set password
        </button>
        {!isSelf && (
          <>
            <button type="button" onClick={() => (account.is_active ? setConfirmDisable(true) : setActive(true).catch(() => {}))}
              className={`${btn} bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-300`}>
              {account.is_active ? 'Disable' : 'Enable'}
            </button>
            <button type="button" onClick={() => setConfirmDelete(true)}
              className={`${btn} bg-red-950/40 border border-red-900/50 hover:bg-red-900/40 text-red-400`}>
              <Trash2 size={15} /> Delete
            </button>
          </>
        )}
      </div>

      <PasswordDialog key={pwFor?.id ?? 'closed'} account={pwFor} onClose={() => setPwFor(null)} />
      <ConfirmDialog
        open={confirmDisable}
        onOpenChange={setConfirmDisable}
        title={`Disable ${account.username}?`}
        description="They’re signed out everywhere and can’t sign in, and their API tokens stop working. Their routines stay but can’t switch devices. You can enable the account again later."
        confirmLabel="Disable"
        busyLabel="Disabling…"
        destructive
        onConfirm={() => setActive(false)}
      />
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${account.username}?`}
        description={`This deletes the account${account.routine_count ? ` and its ${account.routine_count} routine${account.routine_count === 1 ? '' : 's'}` : ''}, along with its settings, memory, tokens and notification devices. It can’t be undone.`}
        confirmLabel="Delete"
        busyLabel="Deleting…"
        destructive
        onConfirm={remove}
      />
    </div>
  );
}

// ------------------------------------------------------------------ page

export function AdminSettings() {
  const { authenticatedFetch, user } = useAuth();
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [newKey, setNewKey] = useState(0);  // remounts the New account dialog, so it opens empty

  const fetchAll = useCallback(async (): Promise<{ accounts: Account[]; rooms: Room[]; devices: Device[] } | null> => {
    try {
      const [u, occ, devs, placements] = await Promise.all([
        authenticatedFetch('/api/admin/users'),
        authenticatedFetch('/api/zones/occupancy'),
        authenticatedFetch('/api/devices'),
        authenticatedFetch('/api/zones/placements'),
      ]);
      if (!u.ok) throw new Error(`HTTP ${u.status}`);
      const accountList: Account[] = await u.json();
      const roomMap: Record<string, { name: string; floor: number }> = occ.ok ? await occ.json() : {};
      const roomList = Object.entries(roomMap).map(([id, r]) => ({ id, name: r.name, floor: r.floor }))
        .sort((a, b) => a.floor - b.floor || a.name.localeCompare(b.name));
      const where: Record<string, string | null> = Object.fromEntries(
        (placements.ok ? await placements.json() as { ieee_address: string; zone_id: string | null }[] : [])
          .map(p => [p.ieee_address, p.zone_id]));
      const twin: Record<string, { friendly_name?: string }> = devs.ok ? (await devs.json()).devices ?? {} : {};
      const deviceList = Object.entries(twin)
        .filter(([ieee]) => ieee.startsWith('0x'))
        .map(([ieee, d]) => ({ ieee, name: d.friendly_name ?? ieee, room: where[ieee] ?? null }))
        .sort((a, b) => a.name.localeCompare(b.name));
      return { accounts: accountList, rooms: roomList, devices: deviceList };
    } catch {
      toast.error('Couldn’t load accounts', { description: 'Can’t reach the hub. Check your connection.' });
      return null;
    }
  }, [authenticatedFetch]);

  useEffect(() => {
    let cancelled = false;
    fetchAll().then(d => {
      if (cancelled) return;
      setAccounts(d?.accounts ?? []);
      if (d) { setRooms(d.rooms); setDevices(d.devices); }
    });
    return () => { cancelled = true; };
  }, [fetchAll]);

  const replace = (a: Account) => setAccounts(prev => (prev ?? []).map(x => (x.id === a.id ? a : x)));

  return (
    <section className={`${card} space-y-4 animate-in fade-in duration-200`}>
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-base font-medium text-neutral-200">Accounts</h2>
          <p className="text-xs text-neutral-500 mt-1 leading-relaxed">
            Who can sign in, and what each member can see and do. Admins can do everything.
          </p>
        </div>
        <button type="button" onClick={() => { setNewKey(k => k + 1); setCreating(true); }} className={`${btn} bg-blue-600 hover:bg-blue-500 text-white`}>
          <Plus size={15} /> New account
        </button>
      </div>

      {accounts === null ? (
        <div className="flex items-center gap-2 text-sm text-neutral-500 py-4"><Loader2 size={15} className="animate-spin" /> Loading…</div>
      ) : (
        <ul className="space-y-2">
          {accounts.map(a => {
            const expanded = open === a.id;
            const isSelf = a.id === user?.id;
            const deviceRules = a.grants.filter(g => !g.scope.startsWith('presence:')).length;
            const summary = a.role === 'admin' ? 'Admin'
              : `Member · ${deviceRules ? `${deviceRules} device rule${deviceRules === 1 ? '' : 's'}` : 'no devices'}`;
            return (
              <li key={a.id} className={`p-3 bg-neutral-950 border rounded-xl ${expanded ? 'border-neutral-700' : 'border-neutral-800/80'}`}>
                <button type="button" onClick={() => setOpen(expanded ? null : a.id)} aria-expanded={expanded}
                  className="w-full flex items-center gap-3 text-left min-h-11">
                  {a.role === 'admin'
                    ? <ShieldCheck size={18} className="text-blue-400 shrink-0" />
                    : <UserRound size={18} className="text-neutral-500 shrink-0" />}
                  <span className="flex-1 min-w-0">
                    <span className="block text-sm text-neutral-200 truncate">
                      {a.username}{isSelf && <span className="text-neutral-500"> (you)</span>}
                    </span>
                    <span className="block text-xs text-neutral-500 truncate">
                      {summary}{!a.is_active && ' · disabled'}
                    </span>
                  </span>
                  <ChevronDown size={16} className={`text-neutral-500 shrink-0 transition-transform ${expanded ? 'rotate-180' : ''}`} />
                </button>
                {expanded && (
                  // Keyed by the server copy, so a save (or someone else's change) re-seeds the form.
                  <AccountEditor key={JSON.stringify(a)} account={a} isSelf={isSelf} rooms={rooms} devices={devices}
                    people={accounts.filter(o => o.id !== a.id && o.is_active).map(o => ({ id: o.id, username: o.username }))}
                    onSaved={replace}
                    onDeleted={() => { setAccounts(prev => (prev ?? []).filter(x => x.id !== a.id)); setOpen(null); }} />
                )}
              </li>
            );
          })}
        </ul>
      )}

      <NewAccountDialog key={newKey} open={creating} onOpenChange={setCreating}
        onCreated={a => { setAccounts(prev => [...(prev ?? []), a]); setOpen(a.id); }} />
    </section>
  );
}
