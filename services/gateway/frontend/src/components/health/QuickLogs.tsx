import { useState } from 'react';
import { toast } from 'sonner';
import { ChevronDown, Beef, Coffee, GlassWater, Minus, Pill, Plus, Smile, Wine, X } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';
import { NumberField } from '../routines/NumberField';
import { fieldInput, send, type Drink } from './api';
import { AMOUNT_RANGE, fmtAmount, logDrink, logSamples } from './logging';

/** A one-off protein amount (grams); more than a preset allows, since it can be a whole meal. */
const CUSTOM_MAX = 300;

const UNIT = { caffeine: 'mg', alcohol: 'drinks', water: 'glasses', creatine: 'g', protein_intake: 'g' } as const;
const ICON = { caffeine: Coffee, alcohol: Wine, water: GlassWater, creatine: Pill, protein_intake: Beef } as const;
const ICON_COLOR = { caffeine: 'text-amber-400', alcohol: 'text-rose-400', water: 'text-sky-400', creatine: 'text-lime-300', protein_intake: 'text-orange-300' } as const;
const CHOOSE = { caffeine: 'Choose a caffeine drink', alcohol: 'Choose a drink', water: 'Choose a water amount', creatine: 'Choose a creatine amount', protein_intake: 'Choose a protein food' } as const;
const TITLE = { caffeine: 'Caffeine', alcohol: 'A drink', water: 'Water', creatine: 'Creatine', protein_intake: 'Protein' } as const;
const DESCRIPTION = {
  caffeine: 'Pick what you’re having. Amounts are caffeine per serving.',
  alcohol: 'Amounts are standard drinks per serving.',
  water: 'Amounts are 8 oz glasses per serving.',
  creatine: 'Amounts are grams per serving.',
  protein_intake: 'Amounts are grams of protein per serving.',
} as const;
const AMOUNT_LABEL = { caffeine: 'Caffeine (mg)', alcohol: 'Standard drinks', water: 'Glasses (8 oz)', creatine: 'Creatine (g)', protein_intake: 'Protein (g)' } as const;
const NAME_HINT = { caffeine: 'e.g. Bang', alcohol: 'e.g. IPA', water: 'e.g. Big bottle', creatine: 'e.g. Gummies', protein_intake: 'e.g. Greek yogurt' } as const;


/** One tap logs the default drink; the arrow opens the list. */
export function DrinkButton({ kind, drinks, today, onDrinks, className = '' }: {
  kind: Drink['kind']; drinks: Drink[]; today: number; onDrinks: (d: Drink[]) => void; className?: string;
}) {
  const [open, setOpen] = useState(false);
  const mine = drinks.filter(d => d.kind === kind);
  const def = mine.find(d => d.default) ?? mine[0];
  const Icon = ICON[kind];
  return (
    <div className={`flex rounded-2xl border border-neutral-800 bg-neutral-900/60 overflow-hidden min-w-0 ${className}`}>
      <button type="button" disabled={!def} onClick={() => def && logDrink(def, 1)}
        className="flex-1 min-w-0 flex items-center gap-3 px-3.5 py-3 text-left hover:bg-neutral-800/60 active:bg-neutral-800 disabled:opacity-50">
        <Icon size={20} className={`${ICON_COLOR[kind]} shrink-0`} />
        <span className="min-w-0">
          <span className="block text-sm font-medium text-neutral-100 truncate">{def ? `+ ${def.name}` : 'No drinks'}</span>
          <span className="block text-xs text-neutral-500 truncate">{fmtAmount(kind, today)} today</span>
        </span>
      </button>
      <button type="button" onClick={() => setOpen(true)} aria-label={CHOOSE[kind]}
        className="w-11 shrink-0 flex items-center justify-center border-l border-neutral-800 text-neutral-400 hover:bg-neutral-800/60 hover:text-neutral-200">
        <ChevronDown size={18} />
      </button>
      <DrinkDialog open={open} onOpenChange={setOpen} kind={kind} drinks={drinks} onDrinks={onDrinks} />
    </div>
  );
}

function DrinkDialog({ open, onOpenChange, kind, drinks, onDrinks }: {
  open: boolean; onOpenChange: (o: boolean) => void; kind: Drink['kind']; drinks: Drink[]; onDrinks: (d: Drink[]) => void;
}) {
  const mine = drinks.filter(d => d.kind === kind);
  const [pick, setPick] = useState<string | null>(null);
  const [count, setCount] = useState(1);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [amount, setAmount] = useState<number | null>(null);
  const [serving, setServing] = useState('');
  const [busy, setBusy] = useState(false);
  // Protein only: log an amount that isn't a preset, optionally named (then offered as a new preset).
  const [custom, setCustom] = useState<'off' | 'form' | 'ask'>('off');
  const [editing, setEditing] = useState(false);
  const chosen = mine.find(d => d.id === pick) ?? mine.find(d => d.default) ?? mine[0];

  const reset = () => { setPick(null); setCount(1); setAdding(false); setName(''); setAmount(null); setServing(''); setCustom('off'); setEditing(false); };
  const close = (o: boolean) => { if (!o) reset(); onOpenChange(o); };

  const saveNew = async () => {
    if (!name.trim() || amount === null) return;
    setBusy(true);
    const res = await send<{ drinks: Drink[] }>('PUT', '/api/health/drinks', {
      drinks: [...drinks, { kind, name: name.trim(), amount, serving: serving.trim() || null, default: false }],
    }, 'save that drink');
    setBusy(false);
    if (!res) return;
    onDrinks(res.drinks);
    const added = res.drinks.find(d => d.kind === kind && d.name.toLowerCase() === name.trim().toLowerCase());
    setPick(added?.id ?? null);
    setAdding(false);
    toast.success(`${name.trim()} saved to your drinks`);
  };

  const customName = name.trim();
  const canSave = !!customName && amount !== null && amount <= AMOUNT_RANGE[kind][1]
    && !mine.some(d => d.name.toLowerCase() === customName.toLowerCase());
  const logCustom = async (save: boolean) => {
    if (amount === null) return;
    setBusy(true);
    const ok = await logSamples([{ metric: kind, value: amount, label: customName || null }],
      `${customName || 'Protein'} · ${fmtAmount(kind, amount)}`);
    if (ok && save) {
      const res = await send<{ drinks: Drink[] }>('PUT', '/api/health/drinks', {
        drinks: [...drinks, { kind, name: customName, amount, serving: null, default: false }],
      }, 'save it as a preset');
      if (res) { onDrinks(res.drinks); toast.success(`${customName} saved to your foods`); }
    }
    setBusy(false);
    if (ok) close(false);
  };

  // Delete a preset (one of each kind always stays, so the one-tap button has something to log).
  const removePreset = async (d: Drink) => {
    const before = drinks;
    setBusy(true);
    const res = await send<{ drinks: Drink[] }>('PUT', '/api/health/drinks', { drinks: drinks.filter(x => x.id !== d.id) }, 'delete that preset');
    setBusy(false);
    if (!res) return;
    onDrinks(res.drinks);
    if (pick === d.id) setPick(null);
    toast.success(`${d.name} deleted`, {
      action: { label: 'Undo', onClick: async () => {
        const back = await send<{ drinks: Drink[] }>('PUT', '/api/health/drinks', { drinks: before }, 'put it back');
        if (back) onDrinks(back.drinks);
      } },
    });
  };

  const log = async () => {
    if (!chosen) return;
    setBusy(true);
    const ok = await logDrink(chosen, count);
    setBusy(false);
    if (ok) close(false);
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <DialogTitle>{TITLE[kind]}</DialogTitle>
        <DialogDescription>{DESCRIPTION[kind]}</DialogDescription>
        {custom === 'ask' ? (
          <>
            <p className="mt-4 text-sm text-neutral-200">
              Save <span className="font-medium">{customName}</span> ({fmtAmount(kind, amount ?? 0)}) as a preset, so it’s one tap next time?
            </p>
            <div className="mt-6 flex gap-3">
              <button type="button" className={dialogButton.cancel} disabled={busy} onClick={() => logCustom(false)}>Just log it</button>
              <button type="button" className={dialogButton.primary} disabled={busy} onClick={() => logCustom(true)}>Log and save</button>
            </div>
          </>
        ) : custom === 'form' ? (
          <>
            <div className="mt-4 space-y-3">
              <label className="block">
                <span className="block text-xs font-medium text-neutral-400 mb-1">Protein (g)</span>
                <NumberField value={amount} onChange={setAmount} min={1} max={CUSTOM_MAX} className={fieldInput} ariaLabel="Grams of protein" />
              </label>
              <label className="block">
                <span className="block text-xs font-medium text-neutral-400 mb-1">What was it? (optional)</span>
                <input className={fieldInput} value={name} maxLength={40} placeholder={NAME_HINT[kind]} onChange={e => setName(e.target.value)} />
              </label>
            </div>
            <div className="mt-6 flex gap-3">
              <button type="button" className={dialogButton.cancel} onClick={() => { setCustom('off'); setName(''); setAmount(null); }}>Back</button>
              <button type="button" className={dialogButton.primary} disabled={amount === null || busy}
                onClick={() => (canSave ? setCustom('ask') : logCustom(false))}>
                {amount === null ? 'Log' : `Log ${fmtAmount(kind, amount)}`}
              </button>
            </div>
          </>
        ) : !adding ? (
          <>
            {editing ? (
              <>
                <div className="mt-4 grid grid-cols-2 gap-2">
                  {mine.map(d => (
                    <div key={d.id} className="min-h-14 rounded-xl border border-neutral-800 bg-neutral-950 pl-3 pr-1 py-1 flex items-center gap-1">
                      <span className="flex-1 min-w-0">
                        <span className="block text-sm text-neutral-100 truncate">{d.name}</span>
                        <span className="block text-xs text-neutral-500">{fmtAmount(kind, d.amount)}{d.serving ? ` / ${d.serving}` : ''}</span>
                      </span>
                      {mine.length > 1 && (
                        <button type="button" aria-label={`Delete ${d.name}`} disabled={busy} onClick={() => removePreset(d)}
                          className="size-10 shrink-0 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center disabled:opacity-40">
                          <X size={16} />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                <p className="mt-3 text-xs text-neutral-500">
                  {mine.length > 1 ? 'Tap × to delete one. ' : ''}One always stays for the one-tap button. Rename, change amounts or pick the one-tap choice in Health → Settings.
                </p>
                <div className="mt-6 flex gap-3">
                  <button type="button" className={dialogButton.primary} onClick={() => setEditing(false)}>Done</button>
                </div>
              </>
            ) : (
            <>
            <div className="mt-4 grid grid-cols-2 gap-2" role="radiogroup" aria-label="Drink">
              {mine.map(d => (
                <button key={d.id} type="button" role="radio" aria-checked={chosen?.id === d.id} onClick={() => setPick(d.id)}
                  className={`min-h-14 rounded-xl border px-3 py-2 text-left transition-colors ${chosen?.id === d.id
                    ? 'border-blue-500/60 bg-blue-500/10' : 'border-neutral-800 bg-neutral-950 hover:bg-neutral-800/60'}`}>
                  <span className="block text-sm text-neutral-100 truncate">{d.name}</span>
                  <span className="block text-xs text-neutral-500">{fmtAmount(kind, d.amount)}{d.serving ? ` / ${d.serving}` : ''}</span>
                </button>
              ))}
              <button type="button" onClick={() => setAdding(true)}
                className="min-h-14 rounded-xl border border-dashed border-neutral-700 px-3 py-2 text-sm text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/40 flex items-center gap-1.5">
                <Plus size={16} /> {kind === 'protein_intake' ? 'New food' : 'New drink'}
              </button>
              {kind === 'protein_intake' && (
                <button type="button" onClick={() => { setName(''); setAmount(null); setCustom('form'); }}
                  className="min-h-14 rounded-xl border border-dashed border-neutral-700 px-3 py-2 text-sm text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/40 flex items-center gap-1.5">
                  <Plus size={16} /> Other amount
                </button>
              )}
            </div>
            <button type="button" onClick={() => setEditing(true)} className="mt-3 text-xs text-blue-300 hover:text-blue-200">
              Edit presets
            </button>
            {chosen && (
              <div className="mt-5 flex items-center justify-between gap-3">
                <span className="text-sm text-neutral-400">How many{chosen.serving ? ` ${chosen.serving}s` : ''}?</span>
                <div className="flex items-center gap-1">
                  <button type="button" aria-label="One fewer" disabled={count <= 1} onClick={() => setCount(c => Math.max(1, c - 1))}
                    className="size-11 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-40 flex items-center justify-center"><Minus size={16} /></button>
                  <span className="w-10 text-center text-lg font-semibold tabular-nums" aria-live="polite">{count}</span>
                  <button type="button" aria-label="One more" disabled={count >= 10} onClick={() => setCount(c => Math.min(10, c + 1))}
                    className="size-11 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-40 flex items-center justify-center"><Plus size={16} /></button>
                </div>
              </div>
            )}
            <div className="mt-6 flex gap-3">
              <button type="button" className={dialogButton.cancel} onClick={() => close(false)}>Cancel</button>
              <button type="button" className={dialogButton.primary} disabled={!chosen || busy} onClick={log}>
                {chosen ? `Log ${fmtAmount(kind, chosen.amount * count)}` : 'Log'}
              </button>
            </div>
            </>
            )}
          </>
        ) : (
          <>
            <div className="mt-4 space-y-3">
              <label className="block">
                <span className="block text-xs font-medium text-neutral-400 mb-1">Name</span>
                <input className={fieldInput} value={name} maxLength={40} autoFocus placeholder={NAME_HINT[kind]}
                  onChange={e => setName(e.target.value)} />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="block text-xs font-medium text-neutral-400 mb-1">{AMOUNT_LABEL[kind]}</span>
                  <NumberField value={amount} onChange={setAmount} min={AMOUNT_RANGE[kind][0]} max={AMOUNT_RANGE[kind][1]}
                    integer={kind === 'caffeine'} className={fieldInput} ariaLabel={UNIT[kind]} />
                </label>
                <label className="block">
                  <span className="block text-xs font-medium text-neutral-400 mb-1">Serving (optional)</span>
                  <input className={fieldInput} value={serving} maxLength={20} placeholder={kind === 'water' ? 'bottle, cup…' : kind === 'creatine' ? 'scoop, gummy…' : kind === 'protein_intake' ? 'scoop, cup, 100 g…' : 'can, cup, shot…'} onChange={e => setServing(e.target.value)} />
                </label>
              </div>
              {kind === 'alcohol' && <p className="text-xs text-neutral-500">A standard drink is about a 12 oz beer, 5 oz of wine or a 1.5 oz shot.</p>}
            </div>
            <div className="mt-6 flex gap-3">
              <button type="button" className={dialogButton.cancel} onClick={() => setAdding(false)}>Back</button>
              <button type="button" className={dialogButton.primary} disabled={!name.trim() || amount === null || busy} onClick={saveNew}>Save drink</button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

const SCALES = [
  { metric: 'mood', label: 'Mood', marks: ['😞', '😕', '😐', '🙂', '😄'], ends: ['Low', 'Great'] },
  { metric: 'energy', label: 'Energy', marks: ['1', '2', '3', '4', '5'], ends: ['Drained', 'Full'] },
  { metric: 'stress', label: 'Stress', marks: ['1', '2', '3', '4', '5'], ends: ['Calm', 'Very'] },
] as const;

export function CheckinDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [vals, setVals] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const complete = SCALES.every(s => vals[s.metric]);
  const save = async () => {
    setBusy(true);
    const ok = await logSamples(SCALES.map(s => ({ metric: s.metric, value: vals[s.metric] })), 'Check-in saved');
    setBusy(false);
    if (ok) { setVals({}); onOpenChange(false); }
  };
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) setVals({}); onOpenChange(o); }}>
      <DialogContent>
        <DialogTitle>Check-in</DialogTitle>
        <DialogDescription>How are you right now?</DialogDescription>
        <div className="mt-5 space-y-5">
          {SCALES.map(s => (
            <fieldset key={s.metric}>
              <legend className="text-sm font-medium text-neutral-200 mb-2">{s.label}</legend>
              <div className="grid grid-cols-5 gap-1.5" role="radiogroup" aria-label={s.label}>
                {s.marks.map((m, i) => (
                  <button key={i} type="button" role="radio" aria-checked={vals[s.metric] === i + 1} aria-label={`${s.label} ${i + 1} of 5`}
                    onClick={() => setVals(v => ({ ...v, [s.metric]: i + 1 }))}
                    className={`min-h-12 rounded-xl border text-lg transition-colors ${vals[s.metric] === i + 1
                      ? 'border-blue-500/60 bg-blue-500/15 text-white' : 'border-neutral-800 bg-neutral-950 text-neutral-400 hover:bg-neutral-800/60'}`}>
                    {m}
                  </button>
                ))}
              </div>
              <div className="flex justify-between text-[11px] text-neutral-500 mt-1"><span>{s.ends[0]}</span><span>{s.ends[1]}</span></div>
            </fieldset>
          ))}
        </div>
        <div className="mt-6 flex gap-3">
          <button type="button" className={dialogButton.cancel} onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="button" className={dialogButton.primary} disabled={!complete || busy} onClick={save}>Save</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export const CheckinIcon = Smile;
