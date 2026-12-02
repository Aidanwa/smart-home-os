import { toast } from 'sonner';
import { healthChanged, send, type Drink } from './api';

export const fmtAmount = (kind: Drink['kind'], v: number) =>
  kind === 'caffeine' ? `${Math.round(v)} mg` : `${+v.toFixed(1)} drink${v === 1 ? '' : 's'}`;

/** Save one reading, with Undo in the toast. */
export async function logSamples(samples: { metric: string; value: number; label?: string | null }[], said: string) {
  const res = await send<{ ids: number[] }>('POST', '/api/health/samples', { samples }, 'log that');
  if (!res) return false;
  healthChanged();
  toast.success(said, {
    action: {
      label: 'Undo',
      onClick: async () => {
        for (const id of res.ids ?? []) await send('DELETE', `/api/health/samples/${id}`, undefined, 'undo that');
        healthChanged();
      },
    },
  });
  return true;
}

export async function logDrink(d: Drink, count: number) {
  const total = d.amount * count;
  const label = count === 1 ? d.name : `${d.name} ×${count}`;
  return logSamples([{ metric: d.kind, value: total, label }], `${label} · ${fmtAmount(d.kind, total)}`);
}
