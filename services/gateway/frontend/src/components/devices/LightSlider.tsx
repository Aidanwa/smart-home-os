import { Slider as SliderPrimitive } from 'radix-ui';

/** A slider with a big touch target that sends only when you let go (or on each key press). */
export function LightSlider({ label, icon, value, min, max, step, track, onChange, onCommit, valueText, shown }: {
  label: string;
  icon: React.ReactNode;
  value: number;
  min: number;
  max: number;
  step: number;
  track: string;
  onChange: (v: number) => void;
  onCommit: (v: number) => void;
  valueText: string;
  /** What the label beside the slider shows; defaults to valueText. */
  shown?: string;
}) {
  return (
    <div data-control className="flex items-center gap-3 w-full">
      <span className="text-neutral-500 shrink-0" aria-hidden>{icon}</span>
      <SliderPrimitive.Root
        value={[value]}
        min={min}
        max={max}
        step={step}
        onValueChange={([v]) => onChange(v)}
        onValueCommit={([v]) => onCommit(v)}
        className="relative flex flex-1 h-8 items-center touch-none select-none cursor-pointer"
      >
        <SliderPrimitive.Track className={`relative h-2 grow rounded-full border border-neutral-700/50 ${track}`} />
        <SliderPrimitive.Thumb
          aria-label={label}
          aria-valuetext={valueText}
          className="block size-5 rounded-full bg-white border-2 border-neutral-800 shadow-md outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
        />
      </SliderPrimitive.Root>
      <span className="text-xs tabular-nums text-neutral-400 w-10 text-right shrink-0">{shown ?? valueText}</span>
    </div>
  );
}
