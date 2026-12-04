import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Camera, Columns2, EyeOff, Lock, Trash2 } from 'lucide-react';
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { request } from '../../lib/api';
import { card, dayLabel, getJSON, primaryBtn, quietBtn, send, type Photo } from './api';

const ANGLES = [['front', 'Front'], ['side', 'Side'], ['back', 'Back'], ['legs', 'Legs'], ['other', 'Other']] as const;
const MAX_EDGE = 1600;

/** Shrink to at most 1600 px on the long edge as a JPEG (about 1 MB or less). Drawing it on a canvas
 *  also drops the photo's metadata, such as location; the hub strips it again anyway. */
async function shrink(file: File): Promise<Blob> {
  const bmp = await createImageBitmap(file);
  const scale = Math.min(1, MAX_EDGE / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  canvas.getContext('2d')!.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close();
  for (const q of [0.85, 0.75, 0.6]) {
    const blob = await new Promise<Blob | null>(r => canvas.toBlob(r, 'image/jpeg', q));
    if (blob && (blob.size < 1_200_000 || q === 0.6)) return blob;
  }
  throw new Error('could not encode');
}

const src = (id: string) => `/api/health/photos/${id}/image`;

export function PhotosView() {
  const [photos, setPhotos] = useState<Photo[] | null>(null);
  const [angle, setAngle] = useState<string>('front');
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<Photo | null>(null);
  const [del, setDel] = useState(false);
  const [compare, setCompare] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    const ps = await getJSON<Photo[]>('/api/health/photos', 'load your photos');
    if (ps) setPhotos(ps);
  }, []);
  useEffect(() => {
    let alive = true;
    const run = () => { if (alive) void load(); };
    run();
    return () => { alive = false; };
  }, [load]);

  const upload = async (f: File) => {
    setBusy(true);
    try {
      const blob = await shrink(f);
      const ok = await request('upload the photo', () => fetch(`/api/health/photos?angle=${angle}`, {
        method: 'POST', headers: { 'Content-Type': 'image/jpeg' }, body: blob,
      }));
      if (ok) { toast.success('Photo saved'); void load(); }
    } catch {
      toast.error('Couldn’t read that photo', { description: 'Try a JPEG or PNG.' });
    } finally {
      setBusy(false);
      if (file.current) file.current.value = '';
    }
  };

  const remove = async () => {
    if (!view) return false;
    const ok = await send('DELETE', `/api/health/photos/${view.id}`, undefined, 'delete the photo');
    if (!ok) return false;
    setView(null);
    void load();
    return true;
  };

  const byDate = new Map<string, Photo[]>();
  for (const p of photos ?? []) byDate.set(p.date, [...(byDate.get(p.date) ?? []), p]);

  return (
    <div className="space-y-4">
      <section className={card}>
        <p className="text-xs text-neutral-500 mb-2 flex items-center gap-1.5"><Lock size={12} /> Encrypted on the hub and only shown here. Tap a photo to see it.</p>
        <div className="flex flex-wrap gap-1.5 mb-3" role="radiogroup" aria-label="Angle">
          {ANGLES.map(([a, label]) => (
            <button key={a} type="button" role="radio" aria-checked={angle === a} onClick={() => setAngle(a)}
              className={`min-h-9 px-3 rounded-lg text-xs ${angle === a ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300'}`}>{label}</button>
          ))}
        </div>
        <div className="flex gap-2">
          <button type="button" className={`${primaryBtn} flex-1 flex items-center justify-center gap-2`} disabled={busy} onClick={() => file.current?.click()}>
            <Camera size={16} /> {busy ? 'Saving…' : 'Add photo'}
          </button>
          {(photos?.length ?? 0) > 1 && (
            <button type="button" className={`${quietBtn} flex items-center gap-2`} onClick={() => setCompare(true)}><Columns2 size={16} /> Compare</button>
          )}
        </div>
        <input ref={file} type="file" accept="image/jpeg,image/png,image/heic,image/*" className="hidden"
          onChange={e => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
      </section>

      {photos === null ? <div className="h-32 rounded-2xl bg-neutral-900/60 animate-pulse" /> : photos.length === 0 ? (
        <p className="text-sm text-neutral-500 text-center py-8">No progress photos yet.</p>
      ) : [...byDate.entries()].map(([date, ps]) => (
        <section key={date}>
          <h2 className="text-xs text-neutral-500 mb-2 px-1">{dayLabel(date, 'long')}</h2>
          <div className="grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-6 xl:grid-cols-8 gap-2">
            {ps.map(p => (
              <button key={p.id} type="button" onClick={() => setView(p)} className="relative aspect-[3/4] overflow-hidden rounded-xl bg-neutral-900">
                {/* Always blurred here, so opening the tab in public shows nothing; a tap opens it sharp. */}
                <img src={src(p.id)} alt={`${p.angle ?? 'Progress'} photo, ${dayLabel(p.date, 'long')}`} loading="lazy" className="h-full w-full object-cover blur-2xl scale-125" />
                <EyeOff size={18} className="absolute inset-0 m-auto text-white/70" aria-hidden />
                {p.angle && <span className="absolute bottom-1 left-1 rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-neutral-200 capitalize">{p.angle}</span>}
              </button>
            ))}
          </div>
        </section>
      ))}

      <Dialog open={!!view} onOpenChange={o => !o && setView(null)}>
        <DialogContent className="max-w-lg">
          {view && (
            <>
              <DialogTitle>{dayLabel(view.date, 'long')}</DialogTitle>
              <DialogDescription className="capitalize">{view.angle ?? 'Photo'}</DialogDescription>
              <img src={src(view.id)} alt="" className="mt-4 w-full rounded-xl" />
              <div className="mt-4 flex gap-2">
                <button type="button" className="min-h-11 px-3 rounded-xl text-neutral-400 hover:text-red-300 hover:bg-neutral-800" aria-label="Delete photo" onClick={() => setDel(true)}><Trash2 size={16} /></button>
                <button type="button" className={`${quietBtn} flex-1`} onClick={() => setView(null)}>Close</button>
              </div>
              <ConfirmDialog open={del} onOpenChange={setDel} title="Delete this photo?" description="It can’t be recovered." confirmLabel="Delete" destructive onConfirm={remove} />
            </>
          )}
        </DialogContent>
      </Dialog>
      <CompareDialog open={compare} onOpenChange={setCompare} photos={photos ?? []} />
    </div>
  );
}

function CompareDialog({ open, onOpenChange, photos }: { open: boolean; onOpenChange: (o: boolean) => void; photos: Photo[] }) {
  const [angle, setAngle] = useState<string>('front');
  const mine = photos.filter(p => (p.angle ?? 'other') === angle);
  const [a, setA] = useState<string | null>(null);
  const [b, setB] = useState<string | null>(null);
  const left = mine.find(p => p.id === a) ?? mine[mine.length - 1];
  const right = mine.find(p => p.id === b) ?? mine[0];
  const pick = (value: string | null, set: (v: string) => void, label: string) => (
    <select aria-label={label} className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-2 text-xs" value={value ?? ''}
      onChange={e => set(e.target.value)}>
      {mine.map(p => <option key={p.id} value={p.id}>{dayLabel(p.date, 'long')}</option>)}
    </select>
  );
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogTitle>Compare</DialogTitle>
        <DialogDescription>Two days, same angle.</DialogDescription>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {ANGLES.map(([x, label]) => (
            <button key={x} type="button" onClick={() => { setAngle(x); setA(null); setB(null); }}
              className={`min-h-9 px-3 rounded-lg text-xs ${angle === x ? 'bg-blue-600 text-white' : 'bg-neutral-800 text-neutral-300'}`}>{label}</button>
          ))}
        </div>
        {mine.length < 2 ? <p className="mt-4 text-sm text-neutral-500">Needs two {angle} photos.</p> : (
          <div className="mt-4 grid grid-cols-2 gap-3">
            {[[left, a, setA, 'Before'], [right, b, setB, 'After']].map(([p, v, set, label]) => (
              <div key={label as string} className="space-y-2">
                {pick((v as string | null) ?? (p as Photo).id, set as (v: string) => void, label as string)}
                <img src={src((p as Photo).id)} alt={`${label}: ${dayLabel((p as Photo).date, 'long')}`} className="w-full rounded-xl aspect-[3/4] object-cover bg-neutral-900" />
              </div>
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
