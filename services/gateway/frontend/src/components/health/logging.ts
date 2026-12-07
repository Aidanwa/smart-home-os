import { toast } from 'sonner';
import { healthChanged, send, type Drink } from './api';

/** Allowed amount per serving (health/drinks.py KINDS). */
export const AMOUNT_RANGE = { caffeine: [1, 1000], alcohol: [0.1, 10], water: [0.1, 10], creatine: [0.5, 30], protein_intake: [1, 150] } as const;

export const fmtAmount = (kind: Drink['kind'], v: number) =>
  kind === 'caffeine' ? `${Math.round(v)} mg`
    : kind === 'water' ? `${+v.toFixed(1)} glass${v === 1 ? '' : 'es'}`
    : kind === 'creatine' || kind === 'protein_intake' ? `${+v.toFixed(1)} g`
      : `${+v.toFixed(1)} drink${v === 1 ? '' : 's'}`;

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
