import { useEffect, useState } from 'react';
import { Check, Copy, Loader2, Smartphone } from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '../../context/AuthContext';
import { request } from '../../lib/api';

/** Per-user calendar (api/calendar_routes.py, docs/calendar.md): a private calendar on the hub,
 *  kept in Radicale, that the iPhone's own Calendar app syncs with over CalDAV. Off by default.
 *  Adding a phone makes a calendar password (shown once; listed with the API tokens) and a
 *  short-lived link to a setup profile that adds the account in a couple of taps.
 *
 *  iOS installs profiles only from Safari itself. From the home-screen app, a normal link opens an
 *  in-app browser that shows a blank page, so there the link uses x-safari-https:// (iOS 17+),
 *  which hands it to Safari. "Copy link" covers anything older. */

interface Phone { server: string; username: string; password: string; profile_url: string; profile_expires_s: number }

function isHomeScreenApp(): boolean {
  return window.matchMedia('(display-mode: standalone)').matches
    || (navigator as Navigator & { standalone?: boolean }).standalone === true;
}

function CopyRow({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      toast.error('Couldn’t copy', { description: `Select the ${label.toLowerCase()} and copy it by hand.` });
    }
  };
  return (
    <div>
      <p className="text-xs text-neutral-500 mb-1">{label}</p>
      <div className="flex gap-2 items-center">
        <code className={`flex-1 min-w-0 break-all select-all text-xs bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5 ${secret ? 'text-blue-200' : 'text-neutral-200'}`}>{value}</code>
        <button type="button" onClick={copy} aria-label={`Copy ${label.toLowerCase()}`}
          className="size-11 flex items-center justify-center shrink-0 rounded-lg bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-200">
          {copied ? <Check size={15} className="text-green-400" /> : <Copy size={15} />}
        </button>
      </div>
    </div>
  );
}

export function CalendarCard() {
  const { authenticatedFetch } = useAuth();
  const [on, setOn] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [adding, setAdding] = useState(false);
  const [phone, setPhone] = useState<Phone | null>(null);

  useEffect(() => {
    let cancelled = false;
    authenticatedFetch('/api/calendar/enabled')
      .then(r => (r.ok ? r.json() : null))
      .then(p => { if (p && !cancelled) setOn(p.enabled === true); })
      .catch(() => { /* stays disabled; the rest of Settings still works */ });
    return () => { cancelled = true; };
  }, [authenticatedFetch]);

  const setEnabled = async (next: boolean) => {
    setSaving(true);
    const ok = await request(next ? 'turn the calendar on' : 'turn the calendar off', () => authenticatedFetch('/api/calendar/enabled', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: next }),
    }));
    setSaving(false);
    if (!ok) return;
    setOn(next);
    if (!next) setPhone(null);
  };

  const addPhone = async () => {
    setAdding(true);
    let res: Response | undefined;
    const ok = await request('set up a phone', async () => (res = await authenticatedFetch('/api/calendar/phones', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'iPhone calendar' }),
    })));
    if (ok && res) setPhone(await res.json());
    setAdding(false);
  };

  const btn = 'flex items-center justify-center gap-1.5 text-sm px-4 min-h-11 rounded-lg font-medium transition-colors shrink-0 disabled:opacity-50';

  return (
    <div className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-base font-medium text-neutral-200">Calendar</h2>
          <p className="text-xs text-neutral-500 mt-0.5">
            A private calendar kept on the hub, not in the cloud. Your iPhone’s Calendar app syncs with it, both ways. Turning it off keeps your events, but phones stop syncing.
          </p>
        </div>
        <div className="flex gap-2 self-start sm:self-center sm:shrink-0" role="radiogroup" aria-label="Calendar">
          {([[true, 'On'], [false, 'Off']] as const).map(([value, label]) => (
            <button key={label} type="button" role="radio" aria-checked={on === value} disabled={on === null || saving}
              onClick={() => on !== value && setEnabled(value)}
              className={`min-w-14 min-h-10 px-4 py-2 text-xs font-medium rounded-lg transition-colors disabled:opacity-50 ${on === value
                ? 'bg-blue-600 text-white' : 'bg-neutral-800 hover:bg-neutral-700 text-neutral-300'}`}>
              {label}
            </button>
          ))}
        </div>
      </div>

      {on && !phone && (
        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
          <button type="button" onClick={addPhone} disabled={adding} className={`${btn} bg-neutral-800 hover:bg-neutral-700 text-neutral-200 self-start`}>
            {adding ? <Loader2 size={15} className="animate-spin" /> : <Smartphone size={15} />} Add to iPhone
          </button>
          <p className="text-xs text-neutral-500">Makes a calendar password for one phone. Revoke it under API tokens.</p>
        </div>
      )}

      {on && phone && (
        <div className="p-4 bg-blue-950/30 border border-blue-900/50 rounded-xl space-y-4">
          <div className="space-y-2">
            <p className="text-sm text-neutral-200">On the iPhone you want to add it to:</p>
            <a href={isHomeScreenApp() ? `x-safari-https://${window.location.host}${phone.profile_url}` : phone.profile_url}
              target={isHomeScreenApp() ? undefined : '_blank'} rel="noopener noreferrer"
              className={`${btn} bg-blue-600 hover:bg-blue-500 text-white self-start w-fit`}>
              <Smartphone size={15} /> Install on this iPhone
            </a>
            <p className="text-xs text-neutral-400 leading-relaxed">
              Opens Safari and downloads a setup profile. Then open Settings, tap <span className="text-neutral-200">Profile Downloaded</span> and
              Install. The link works for {Math.round(phone.profile_expires_s / 60)} minutes. If Safari doesn’t open, copy the link and paste it into Safari.
            </p>
            <CopyRow label="Setup link" value={`${window.location.origin}${phone.profile_url}`} />
          </div>
          <div className="space-y-3">
            <p className="text-xs text-neutral-400 leading-relaxed">
              Or add it by hand: Settings → Apps → Calendar → Calendar Accounts → Add Account → Other → Add CalDAV Account.
              The password won’t be shown again.
            </p>
            <CopyRow label="Server" value={phone.server} />
            <CopyRow label="User name" value={phone.username} />
            <CopyRow label="Password" value={phone.password} secret />
          </div>
          <button type="button" onClick={() => setPhone(null)} className="text-xs text-neutral-400 hover:text-neutral-200 min-h-11">Done</button>
        </div>
      )}
    </div>
  );
}
