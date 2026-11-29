import { useState } from 'react';
import { Sun, Thermometer } from 'lucide-react';
import { Slider as SliderPrimitive } from 'radix-ui';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { ColorRow } from './LightExtras';
import { LightSlider } from './LightSlider';

interface Level {
  value: number;
  onChange: (v: number) => void;
  onCommit: (v: number) => void;
}

/** A tile's brightness slider: no icon or number (the status line has it). Sends when you let go. */
export function TileSlider({ label, value, tint, onChange, onCommit }: Level & { label: string; tint: string }) {
  return (
    <SliderPrimitive.Root data-control value={[value]} min={1} max={100} step={1}
      onValueChange={([v]) => onChange(v)} onValueCommit={([v]) => onCommit(v)}
      className="relative flex w-full h-7 items-center touch-none select-none cursor-pointer">
      <SliderPrimitive.Track className="relative h-1.5 grow rounded-full bg-neutral-700 overflow-hidden">
        <SliderPrimitive.Range className="absolute h-full" style={{ background: tint }} />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb aria-label={label} aria-valuetext={`${value}%`}
        className="block size-4 rounded-full bg-white shadow-md outline-none focus-visible:ring-2 focus-visible:ring-blue-400" />
    </SliderPrimitive.Root>
  );
}

/** The dot on a lit tile: shows the light's colour and opens its brightness, warmth and colour. */
export function LightPanel({ name, tint, brightness, warmth, color }: {
  name: string;
  tint: string;
  brightness?: Level;
  warmth?: Level;
  /** current: the colour it shows, null while it shows a white. */
  color?: { current: string | null; onPick: (hex: string) => void };
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'white' | 'color'>('white');
  const both = !!warmth && !!color;
  const shown = both ? mode : warmth ? 'white' : 'color';

  return (
    <>
      <button type="button" aria-label={`${name}: warmth and colour`} title="Warmth and colour"
        onClick={() => { setMode(color?.current ? 'color' : 'white'); setOpen(true); }}
        className="pointer-events-auto flex size-9 shrink-0 items-center justify-center rounded-full hover:bg-neutral-700/60 outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
        <span className="size-[18px] rounded-full border-2 border-white/30" style={{ background: tint }} />
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogTitle className="[overflow-wrap:anywhere]">{name}</DialogTitle>
          <DialogDescription className="sr-only">Brightness, warmth and colour</DialogDescription>
          <div className="mt-4 space-y-4">
            {brightness && (
              <LightSlider label={`${name} brightness`} icon={<Sun size={14} />} min={1} max={100} step={1}
                track="bg-gradient-to-r from-neutral-800 to-white" valueText={`${brightness.value}%`} {...brightness} />
            )}
            {both && (
              <div className="flex bg-neutral-950 p-1 rounded-xl border border-neutral-800" role="group" aria-label="White or colour">
                {(['white', 'color'] as const).map(m => (
                  <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
                    className={`flex-1 min-h-10 rounded-lg text-sm font-medium ${mode === m ? 'bg-neutral-700 text-white' : 'text-neutral-400 hover:text-neutral-200'}`}>
                    {m === 'white' ? 'White' : 'Colour'}
                  </button>
                ))}
              </div>
            )}
            {shown === 'white' && warmth && (
              <LightSlider label={`${name} warmth`} icon={<Thermometer size={14} />} min={0} max={100} step={1}
                track="bg-gradient-to-r from-[#8cb8ff] via-white to-[#ffb347]" valueText={`${warmth.value}% warm`}
                shown={color?.current ? '—' : `${warmth.value}%`} {...warmth} />
            )}
            {shown === 'color' && color && <ColorRow name={name} current={color.current} onPick={color.onPick} />}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
