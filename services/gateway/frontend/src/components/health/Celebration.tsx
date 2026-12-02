import type { ReactNode } from 'react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog';
import { dialogButton } from '../ui/dialog-styles';

const COLORS = ['#60a5fa', '#34d399', '#fbbf24', '#f472b6', '#a78bfa', '#f87171'];

// Made once, when the module loads (rendering must stay pure).
const BITS = Array.from({ length: 36 }, (_, i) => ({
  left: Math.random() * 100, delay: Math.random() * 0.4, dur: 1.6 + Math.random() * 1.2,
  rot: Math.random() * 720 - 360, drift: Math.random() * 80 - 40, color: COLORS[i % COLORS.length],
  w: 6 + Math.random() * 5, h: 8 + Math.random() * 8,
}));

/** A short burst of confetti behind the dialog. Skipped for people who ask for less motion. */
function Confetti() {
  const bits = BITS;
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 z-[81] overflow-hidden motion-reduce:hidden">
      <style>{`@keyframes shos-fall { 0% { transform: translate3d(0,-10vh,0) rotate(0); opacity: 1 }
        100% { transform: translate3d(var(--dx), 105vh, 0) rotate(var(--rot)); opacity: .9 } }`}</style>
      {bits.map((b, i) => (
        <span key={i} className="absolute top-0 rounded-[2px]" style={{
          left: `${b.left}%`, width: b.w, height: b.h, background: b.color,
          animation: `shos-fall ${b.dur}s cubic-bezier(.2,.6,.4,1) ${b.delay}s both`,
          ['--dx' as string]: `${b.drift}px`, ['--rot' as string]: `${b.rot}deg`,
        }} />
      ))}
    </div>
  );
}

/** The "you did it" moment: daily tasks all done, or a workout finished. */
export function Celebration({ open, onOpenChange, emoji, title, subtitle, children, wide }: {
  open: boolean; onOpenChange: (o: boolean) => void; emoji: string; title: string; subtitle?: ReactNode;
  children?: ReactNode; wide?: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <Confetti />}
      <DialogContent className={wide ? 'max-w-lg' : 'max-w-sm'}>
        <div className="text-center pt-2">
          <div className="text-5xl mb-3 motion-safe:animate-in motion-safe:zoom-in-50 motion-safe:duration-500" aria-hidden>{emoji}</div>
          <DialogTitle className="pr-0 text-xl">{title}</DialogTitle>
          {subtitle ? <DialogDescription className="mt-2">{subtitle}</DialogDescription>
            : <DialogDescription className="sr-only">{title}</DialogDescription>}
        </div>
        {children}
        <div className="mt-6 flex">
          <button type="button" className={dialogButton.primary} onClick={() => onOpenChange(false)}>Nice</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
