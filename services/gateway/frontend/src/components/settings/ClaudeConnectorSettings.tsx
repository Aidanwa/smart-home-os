import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, Sparkles, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '../../context/AuthContext';
import { request } from '../../lib/api';
import { ConfirmDialog } from '../ui/dialog';

/** Claude connections (services/gateway/connector/, docs/claude-connector.md): Claude acting as you
 *  through /mcp. Each is approved on the hub's own page, with health, calendar and to-do only if ticked
 *  there. Ending one stops it at once. Browser only, like API tokens. */

interface Connection { id: string; name: string; areas: string[]; created_at: string | null; last_used_at: string | null }
interface Listing { tailnet_url: string; public_url: string | null; areas: Record<string, string>; connections: Connection[] }

const AREA_NAMES: Record<string, string> = { health: 'health', calendar: 'calendar', todo: 'to-do list' };

function since(iso: string | null): string {
  if (!iso) return 'never';
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export function ClaudeConnectorSettings() {
  const { authenticatedFetch } = useAuth();
  const [data, setData] = useState<Listing | null>(null);
  const [ending, setEnding] = useState<Connection | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const fetchList = useCallback(async (): Promise<Listing | null> => {
    try {
      const res = await authenticatedFetch('/api/connector/connections');
      return res.ok ? await res.json() as Listing : null;
    } catch {
      toast.error('Couldn’t load Claude connections', { description: 'Can’t reach the hub. Check your connection.' });
      return null;
    }
  }, [authenticatedFetch]);
  const load = () => fetchList().then(d => { if (d) setData(d); });

  useEffect(() => {
    let cancelled = false;
    fetchList().then(d => { if (d && !cancelled) setData(d); });
    return () => { cancelled = true; };
  }, [fetchList]);

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(url);
    } catch {
      toast.error('Couldn’t copy', { description: 'Select the address and copy it by hand.' });
    }
  };

  // Throwing keeps the confirm dialog open after a failure (the toast says why).
  const end = async () => {
    if (!ending) return;
    const ok = await request('end the connection', () => authenticatedFetch(`/api/connector/connections/${ending.id}`, { method: 'DELETE' }));
    if (!ok) throw new Error('not ended');
    toast.success(`Ended “${ending.name}”`);
    load();
  };

  const urlRow = (label: string, url: string) => (
    <div className="space-y-1">
      <p className="text-xs text-neutral-500">{label}</p>
      <div className="flex gap-2 items-center">
        <code className="flex-1 min-w-0 break-all select-all text-xs text-neutral-300 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2.5">{url}</code>
        <button type="button" onClick={() => copy(url)} aria-label={`Copy ${label}`}
          className="size-11 flex items-center justify-center rounded-lg bg-neutral-900 border border-neutral-800 hover:bg-neutral-800 text-neutral-200 shrink-0">
          {copied === url ? <Check size={15} className="text-green-400" /> : <Copy size={15} />}
        </button>
      </div>
    </div>
  );

  return (
    <section className="bg-neutral-900/40 border border-neutral-800 p-6 rounded-xl space-y-4 animate-in fade-in duration-200">
      <div>
        <h2 className="text-base font-medium text-neutral-200">Claude</h2>
        <p className="text-xs text-neutral-500 mt-1 leading-relaxed">
          Let Claude (the Claude apps, claude.ai or Claude Code) control the house as you. Add the address below as a custom
          connector in Claude, then sign in and approve on the page it opens. Health, calendar and to-do are off unless you tick
          them there. Anything Claude reads is kept in your Claude chats.
        </p>
      </div>

      {data && (
        <div className="space-y-3">
          {data.public_url
            ? urlRow('Claude apps and claude.ai', data.public_url)
            : <p className="text-xs text-neutral-500">The Claude apps need the hub on the internet, which isn’t set up. Claude Code on a computer on your tailnet can connect now.</p>}
          {urlRow('Claude Code (on the tailnet)', data.tailnet_url)}
        </div>
      )}

      {data && data.connections.length > 0 && (
        <ul className="space-y-2">
          {data.connections.map(c => (
            <li key={c.id} className="flex items-center gap-3 p-3 bg-neutral-950 border border-neutral-800/80 rounded-xl">
              <Sparkles size={18} className="text-neutral-500 shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-sm text-neutral-200 truncate">{c.name}</p>
                <p className="text-xs text-neutral-500 truncate">
                  {c.areas.length ? `House + ${c.areas.map(a => AREA_NAMES[a] ?? a).join(', ')}` : 'House only'}
                  {' · '}added {since(c.created_at)} · last used {since(c.last_used_at)}
                </p>
              </div>
              <button type="button" onClick={() => setEnding(c)} aria-label={`End ${c.name}`}
                className="size-11 flex items-center justify-center rounded-lg text-neutral-500 hover:text-red-400 hover:bg-neutral-800/60 shrink-0">
                <Trash2 size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        open={ending !== null}
        onOpenChange={o => { if (!o) setEnding(null); }}
        title={`End “${ending?.name ?? ''}”?`}
        description="Claude loses access at once. To use it again, reconnect from Claude and approve it here."
        confirmLabel="End connection"
        busyLabel="Ending…"
        destructive
        onConfirm={end}
      />
    </section>
  );
}
