import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Download, Plus, Star, Trash2 } from 'lucide-react';
import { ConfirmDialog } from '../ui/dialog';
import { NumberField } from '../routines/NumberField';
import { HealthReminders } from './HealthReminders';
import { kgTo, round, toKg, useUnits } from '../../lib/units';
import { AMOUNT_RANGE } from './logging';
import { card, fieldInput, getJSON, healthChanged, primaryBtn, sectionTitle, send, type Drink, type GoalKey, type Profile, type TaskKey } from './api';

const GOALS: { key: GoalKey; label: string; unit: string; min: number; max: number }[] = [
  { key: 'journal_words', label: 'Journal words a day', unit: 'words', min: 1, max: 10000 },
  { key: 'steps', label: 'Steps a day', unit: 'steps', min: 1, max: 100000 },
  { key: 'outside_minutes', label: 'Time outside a day', unit: 'min', min: 1, max: 1440 },
  { key: 'water_glasses', label: 'Glasses of water a day', unit: 'glasses', min: 1, max: 40 },
  { key: 'creatine_grams', label: 'Creatine a day', unit: 'g', min: 1, max: 50 },
  { key: 'protein_grams', label: 'Protein a day', unit: 'g', min: 1, max: 500 },
  { key: 'workouts_per_week', label: 'Workouts a week', unit: '', min: 1, max: 21 },
  { key: 'cardio_minutes', label: 'Cardio minutes a week (hard ones count double)', unit: 'min', min: 1, max: 2000 },
];

const label = 'block text-xs font-medium text-neutral-400 mb-1';

export function HealthSettings({ profile, onProfile }: { profile: Profile; onProfile: (p: Profile) => void }) {
  const units = useUnits();
  const imperial = units.weight === 'lb';
  const [p, setP] = useState(profile);
  const [saving, setSaving] = useState(false);
  const totalIn = p.height_cm ? p.height_cm / 2.54 : null;
  const [ft, setFt] = useState<number | null>(totalIn === null ? null : Math.floor(totalIn / 12));
  const [inch, setInch] = useState<number | null>(totalIn === null ? null : Math.round(totalIn % 12));

  const save = async () => {
    const height_cm = imperial ? (ft !== null ? round(((ft * 12) + (inch ?? 0)) * 2.54, 1) : null) : p.height_cm;
    setSaving(true);
    const res = await send<Profile & { weighins_recalculated: number }>('PUT', '/api/health/profile', {
      height_cm, birth_date: p.birth_date, sex: p.sex, uses_scale: p.uses_scale, scale_margin_kg: p.scale_margin_kg,
      start_weight_kg: p.start_weight_kg, goals: p.goals, daily_tasks: p.daily_tasks,
    }, 'save your health settings');
    setSaving(false);
    if (!res) return;
    onProfile(res);
    setP(res);
    healthChanged();
    toast.success('Saved', res.weighins_recalculated ? { description: `Body composition redone for ${res.weighins_recalculated} weigh-in${res.weighins_recalculated === 1 ? '' : 's'}.` } : undefined);
  };

  const toggleTask = (k: TaskKey) => setP(x => ({ ...x, daily_tasks: x.daily_tasks.includes(k) ? x.daily_tasks.filter(t => t !== k) : [...x.daily_tasks, k] }));

  return (
    <div className="grid gap-4 xl:grid-cols-2 items-start">
    <div className="space-y-4">
      <section className={card}>
        <h2 className={sectionTitle}>Daily tasks</h2>
        <p className="text-xs text-neutral-500 mt-1">What you tick off every day. When they’re all done, Today celebrates; missed ones show in the week strip.</p>
        <div className="mt-3 space-y-1">
          {p.task_options.map(t => {
            const needs = t.goal && !p.goals[t.goal];
            return (
              <label key={t.key} className={`flex items-center gap-3 min-h-11 ${needs ? 'opacity-50' : ''}`}>
                <input type="checkbox" className="size-5 accent-blue-500" checked={p.daily_tasks.includes(t.key)} disabled={!!needs && !p.daily_tasks.includes(t.key)}
                  onChange={() => toggleTask(t.key)} />
                <span className="text-sm text-neutral-200">{t.label}</span>
                {needs && <span className="text-xs text-neutral-500">set a goal below first</span>}
              </label>
            );
          })}
        </div>
      </section>

      <HealthReminders />

      <section className={card}>
        <h2 className={sectionTitle}>Goals</h2>
        <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
          {GOALS.map(g => (
            <label key={g.key} className="block">
              <span className={label}>{g.label}</span>
              <div className="flex items-center gap-2">
                <NumberField value={p.goals[g.key] ?? null} min={g.min} max={g.max} integer className={fieldInput} ariaLabel={g.label}
                  onChange={v => setP(x => ({ ...x, goals: { ...x.goals, [g.key]: v } }))} />
                {p.goals[g.key] !== undefined && g.key !== 'journal_words' && (
                  <button type="button" className="text-xs text-neutral-500 hover:text-neutral-300 shrink-0"
                    onClick={() => setP(x => { const goals = { ...x.goals }; delete goals[g.key]; return { ...x, goals, daily_tasks: x.daily_tasks.filter(t => x.task_options.find(o => o.key === t)?.goal !== g.key) }; })}>
                    Clear
                  </button>
                )}
              </div>
            </label>
          ))}
        </div>
      </section>

      <section className={card}>
        <h2 className={sectionTitle}>Body and scale</h2>
        <p className="text-xs text-neutral-500 mt-1">The scale’s body composition needs height, birth date and sex. Changing them recalculates past weigh-ins.</p>
        <div className="mt-3 grid grid-cols-1 sm:grid-cols-3 gap-3">
          {imperial ? (
            <div>
              <span className={label}>Height</span>
              <div className="flex items-center gap-2">
                <NumberField value={ft} onChange={setFt} min={2} max={8} integer className={fieldInput} ariaLabel="Feet" /><span className="text-xs text-neutral-500">ft</span>
                <NumberField value={inch} onChange={setInch} min={0} max={11} integer className={fieldInput} ariaLabel="Inches" /><span className="text-xs text-neutral-500">in</span>
              </div>
            </div>
          ) : (
            <label className="block">
              <span className={label}>Height (cm)</span>
              <NumberField value={p.height_cm} onChange={v => setP(x => ({ ...x, height_cm: v }))} min={50} max={250} className={fieldInput} ariaLabel="Height" />
            </label>
          )}
          <label className="block">
            <span className={label}>Birth date</span>
            <input type="date" className={fieldInput} value={p.birth_date ?? ''} onChange={e => setP(x => ({ ...x, birth_date: e.target.value || null }))} />
          </label>
          <label className="block">
            <span className={label}>Sex (for the formula)</span>
            <select className={fieldInput} value={p.sex ?? ''} onChange={e => setP(x => ({ ...x, sex: (e.target.value || null) as Profile['sex'] }))}>
              <option value="">Not set</option><option value="male">Male</option><option value="female">Female</option>
            </select>
          </label>
        </div>
        <label className="mt-4 flex items-center gap-3 min-h-11">
          <input type="checkbox" className="size-5 accent-blue-500" checked={p.uses_scale} onChange={e => setP(x => ({ ...x, uses_scale: e.target.checked }))} />
          <span className="text-sm text-neutral-200">I use the scale</span>
        </label>
        {p.uses_scale && (
          <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className={label}>Starting weight ({units.weight})</span>
              <NumberField value={p.start_weight_kg === null ? null : round(kgTo(p.start_weight_kg, units.weight), 1)} min={20} max={900} className={fieldInput} ariaLabel="Starting weight"
                onChange={v => setP(x => ({ ...x, start_weight_kg: round(toKg(v, units.weight), 2) }))} />
              <span className="block text-[11px] text-neutral-500 mt-1">So your first weigh-in can be matched to you.</span>
            </label>
            <label className="block">
              <span className={label}>Match within ± ({units.weight})</span>
              <NumberField value={round(kgTo(p.scale_margin_kg, units.weight), 1)} min={1} max={33} className={fieldInput} ariaLabel="Matching margin"
                onChange={v => setP(x => ({ ...x, scale_margin_kg: Math.min(15, Math.max(0.5, round(toKg(v, units.weight), 2))) }))} />
              <span className="block text-[11px] text-neutral-500 mt-1">Weigh-ins this close to your usual weight are yours, unless someone else’s range fits too.</span>
            </label>
          </div>
        )}
      </section>

      <div className="flex justify-end">
        <button type="button" className={primaryBtn} disabled={saving} onClick={save}>{saving ? 'Saving…' : 'Save'}</button>
      </div>

    </div>
    <div className="space-y-4">
      <DrinksEditor />
      <ExportData />
      <DeleteAll />
    </div>
    </div>
  );
}

function DrinksEditor() {
  const [drinks, setDrinks] = useState<Drink[] | null>(null);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    let alive = true;
    (async () => {
      const d = await getJSON<{ drinks: Drink[] }>('/api/health/drinks', 'load your drinks');
      if (alive && d) setDrinks(d.drinks);
    })();
    return () => { alive = false; };
  }, []);
  const edit = (id: string, patch: Partial<Drink>) => { setDrinks(ds => ds!.map(d => (d.id === id ? { ...d, ...patch } : d))); setDirty(true); };
  const makeDefault = (d: Drink) => { setDrinks(ds => ds!.map(x => (x.kind === d.kind ? { ...x, default: x.id === d.id } : x))); setDirty(true); };
  const save = async () => {
    const res = await send<{ drinks: Drink[] }>('PUT', '/api/health/drinks', { drinks }, 'save your drinks');
    if (res) { setDrinks(res.drinks); setDirty(false); healthChanged(); toast.success('Drinks saved'); }
  };
  if (!drinks) return null;
  return (
    <section className={card}>
      <h2 className={sectionTitle}>Quick logs</h2>
      <p className="text-xs text-neutral-500 mt-1">The star is the one-tap choice. Per serving: caffeine in mg, alcohol in standard drinks, water in 8 oz glasses, creatine and protein in grams.</p>
      {(['caffeine', 'alcohol', 'water', 'creatine', 'protein_intake'] as const).map(kind => (
        <div key={kind} className="mt-4">
          <p className="text-xs text-neutral-400 mb-1">{kind === 'caffeine' ? 'Caffeine' : kind === 'alcohol' ? 'Alcohol' : kind === 'water' ? 'Water' : kind === 'creatine' ? 'Creatine' : 'Protein'}</p>
          <ul className="space-y-1.5">
            {drinks.filter(d => d.kind === kind).map(d => (
              <li key={d.id} className="grid grid-cols-[2.25rem_1fr_5rem_2.25rem] gap-2 items-center">
                <button type="button" aria-label={d.default ? `${d.name} is the one-tap drink` : `Make ${d.name} the one-tap drink`} aria-pressed={d.default}
                  onClick={() => makeDefault(d)} className={`size-9 rounded-lg flex items-center justify-center ${d.default ? 'text-amber-300' : 'text-neutral-600 hover:text-neutral-300'}`}>
                  <Star size={16} fill={d.default ? 'currentColor' : 'none'} />
                </button>
                <input className={fieldInput} value={d.name} maxLength={40} aria-label="Name" onChange={e => edit(d.id, { name: e.target.value })} />
                <NumberField value={d.amount} onChange={v => edit(d.id, { amount: v })} min={AMOUNT_RANGE[kind][0]} max={AMOUNT_RANGE[kind][1]}
                  integer={kind === 'caffeine'} className={fieldInput} ariaLabel={kind === 'caffeine' ? 'mg' : kind === 'alcohol' ? 'Standard drinks' : kind === 'water' ? 'Glasses' : 'Grams'} />
                <button type="button" aria-label={`Remove ${d.name}`} onClick={() => { setDrinks(ds => ds!.filter(x => x.id !== d.id)); setDirty(true); }}
                  className="size-9 rounded-lg text-neutral-500 hover:text-red-300 hover:bg-neutral-800 flex items-center justify-center"><Trash2 size={15} /></button>
              </li>
            ))}
          </ul>
          <button type="button" className="mt-2 text-xs text-blue-300 hover:text-blue-200 inline-flex items-center gap-1"
            onClick={() => { setDrinks(ds => [...ds!, { id: '', kind, name: '', amount: kind === 'caffeine' ? 100 : kind === 'creatine' ? 5 : kind === 'protein_intake' ? 20 : 1, serving: null, default: false }]); setDirty(true); }}>
            <Plus size={14} /> Add
          </button>
        </div>
      ))}
      {dirty && <div className="mt-4 flex justify-end"><button type="button" className={primaryBtn} onClick={save}>Save drinks</button></div>}
    </section>
  );
}

function ExportData() {
  return (
    <section className={`${card} flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3`}>
      <div>
        <h2 className="text-sm font-medium text-neutral-100">Download my data</h2>
        <p className="text-xs text-neutral-500 mt-0.5">A zip of everything here: readings, weigh-ins and workouts as spreadsheets (CSV), your journal as text files, and your photos. Keep it somewhere private.</p>
      </div>
      <a href="/api/health/export" download className={`${primaryBtn} inline-flex items-center justify-center gap-2 shrink-0`}>
        <Download size={16} /> Download
      </a>
    </section>
  );
}

function DeleteAll() {
  const [open, setOpen] = useState(false);
  const run = async () => {
    const ok = await send('DELETE', '/api/health/me', undefined, 'delete your health data');
    if (!ok) return false;
    toast.success('All your health data was deleted');
    window.location.hash = 'health';
    window.location.reload();
    return true;
  };
  return (
    <section className="bg-red-950/10 border border-red-900/30 p-4 sm:p-5 rounded-2xl flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
      <div>
        <h2 className="text-sm font-medium text-red-400">Delete all my health data</h2>
        <p className="text-xs text-neutral-500 mt-0.5">Readings, weigh-ins, workouts, journal, photos and these settings. Can’t be undone.</p>
      </div>
      <button type="button" onClick={() => setOpen(true)} className="min-h-11 px-4 rounded-xl text-sm bg-red-950/40 hover:bg-red-900/50 text-red-400 border border-red-900/50">Delete…</button>
      <ConfirmDialog open={open} onOpenChange={setOpen} title="Delete all your health data?" destructive confirmLabel="Delete everything" busyLabel="Deleting…"
        description="Every reading, weigh-in, workout, journal page and photo is deleted for good." onConfirm={run} />
    </section>
  );
}
