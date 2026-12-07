import { STATUS_COLOR, type GroupStatus } from './muscles';

// Front and back outlines, drawn as the left half of a 200 × 440 figure and mirrored. Each region
// is one head or headless muscle (health/muscles.py); a few leaves aren't drawn (the deep quad).
type Region = [key: string, d: string];

const BASE = [
  'M100,58 L88,58 C78,62 64,62 56,70 C50,78 50,92 52,104 L66,112 L70,130 C70,160 72,180 74,196 C72,206 70,214 68,222 L100,222 Z',
  'M52,100 C46,120 45,140 47,160 L62,160 C64,140 64,120 64,104 Z',
  'M47,162 C40,182 39,204 42,226 L56,226 C58,204 60,184 62,162 Z',
  'M68,214 C64,250 66,290 74,328 L98,328 L100,222 Z',
  'M74,330 C70,360 72,392 78,418 L95,418 C97,392 98,360 97,330 Z',
  'M76,418 L96,418 L98,430 L72,432 Z',
];

const FRONT: Region[] = [
  ['traps_upper', 'M91,57 L76,64 L91,65 Z'],
  ['delt_side', 'M78,63 C64,63 54,72 52,90 L57,102 C58,88 62,76 72,70 Z'],
  ['delt_front', 'M84,65 C74,68 64,78 60,100 L68,106 C70,92 76,80 88,72 Z'],
  ['pec_clavicular', 'M99,66 L88,68 C80,72 74,80 71,88 L99,86 Z'],
  ['pec_sternal', 'M99,88 L71,90 C69,100 72,110 82,114 C90,116 96,114 99,110 Z'],
  ['serratus_anterior', 'M71,113 L66,110 L67,128 L73,126 Z'],
  ['biceps_long', 'M53,106 C48,120 47,138 50,154 L56,154 L57,108 Z'],
  ['biceps_short', 'M57,108 L56,154 L61,152 C64,136 64,120 62,106 Z'],
  ['brachialis', 'M48,140 C46,148 47,156 49,160 L53,158 L51,144 Z'],
  ['brachioradialis', 'M48,164 C42,182 41,200 43,222 L48,222 C48,200 50,182 55,166 Z'],
  ['wrist_flexors', 'M55,166 C52,186 50,204 50,222 L55,222 C57,202 59,184 61,164 Z'],
  ['rectus_abdominis', 'M99,117 L87,117 C85,140 85,168 89,192 L99,194 Z'],
  ['obliques', 'M86,117 L73,128 C72,152 74,174 80,194 L88,194 C85,170 84,140 86,117 Z'],
  ['hip_flexors', 'M80,198 L91,198 L96,216 L84,214 Z'],
  ['adductors', 'M99,224 L91,224 C88,246 90,266 96,284 L99,284 Z'],
  ['vastus_lateralis', 'M70,220 C64,250 66,286 76,318 L83,318 C78,286 78,250 82,222 Z'],
  ['rectus_femoris', 'M83,222 C79,250 80,280 85,306 L91,306 C92,278 92,250 90,224 Z'],
  ['vastus_medialis', 'M92,286 C89,298 90,310 95,320 L99,316 L99,288 Z'],
  ['tibialis_anterior', 'M84,334 C80,358 81,388 85,412 L90,412 C91,388 91,358 89,334 Z'],
  ['gastrocnemius', 'M76,336 C72,356 73,378 78,398 L82,398 C80,378 80,356 82,336 Z'],
  ['gastrocnemius', 'M91,336 C96,354 96,376 93,396 L91,396 C92,376 92,356 90,336 Z'],
];

const BACK: Region[] = [
  ['traps_upper', 'M99,50 L92,52 C88,60 82,64 72,68 L99,72 Z'],
  ['traps_mid', 'M99,72 L74,68 L84,80 L99,84 Z'],
  ['rhomboids', 'M99,84 L86,82 L88,104 L99,110 Z'],
  ['traps_lower', 'M99,110 L88,104 L94,132 L99,138 Z'],
  ['delt_side', 'M70,64 C58,66 52,76 52,92 L56,96 C56,82 62,72 74,68 Z'],
  ['delt_rear', 'M74,68 C64,72 58,82 58,98 L66,96 C68,84 74,76 82,72 Z'],
  ['rotator_cuff', 'M85,82 L78,79 C74,86 75,96 80,102 L87,100 Z'],
  ['teres_major', 'M80,104 L70,104 L74,114 L84,110 Z'],
  ['lats', 'M87,110 L70,108 C68,128 72,150 84,172 L96,176 L93,140 Z'],
  ['erector_spinae', 'M99,140 L93,142 C91,162 91,182 93,198 L99,200 Z'],
  ['obliques', 'M84,175 L72,158 C70,176 72,188 78,198 L92,198 Z'],
  ['glute_med', 'M78,199 C70,203 68,212 70,222 L82,214 L90,202 Z'],
  ['glute_max', 'M99,202 L90,202 C76,210 70,230 76,252 C84,258 93,258 99,254 Z'],
  ['biceps_femoris', 'M76,258 C72,282 72,302 78,324 L86,324 C84,302 84,282 87,260 Z'],
  ['semitendinosus', 'M87,260 C85,282 85,302 87,324 L92,324 C92,302 92,282 92,260 Z'],
  ['semimembranosus', 'M92,260 L92,324 L97,324 C99,302 99,282 98,260 Z'],
  ['triceps_long', 'M60,100 C62,116 62,134 60,150 L55,150 L56,102 Z'],
  ['triceps_lateral', 'M56,102 L55,150 L50,148 C46,130 46,114 52,100 Z'],
  ['triceps_medial', 'M50,151 L60,151 L58,160 L52,160 Z'],
  ['wrist_extensors', 'M48,164 C42,182 41,202 43,222 L56,222 C58,202 60,182 61,164 Z'],
  ['gastrocnemius', 'M78,334 C72,352 75,372 85,384 C93,374 97,352 94,334 Z'],
  ['soleus', 'M80,385 C80,398 82,410 84,416 L90,416 C92,410 94,398 92,385 C88,391 84,391 80,385 Z'],
];

export interface BodyMapProps {
  leaves: Record<string, { per_week: number; group: string }>;
  groups: Record<string, { status: GroupStatus; max: number }>;
  selected: string | null;
  onSelect: (group: string) => void;
}

function Figure({ regions, label, leaves, groups, selected, onSelect }: BodyMapProps & { regions: Region[]; label: string }) {
  const fill = (key: string) => {
    const leaf = leaves[key];
    const g = leaf ? groups[leaf.group] : undefined;
    if (!leaf || !g || leaf.per_week <= 0) return { color: STATUS_COLOR.none, opacity: 1 };
    if (g.status === 'ignored') return { color: STATUS_COLOR.ignored, opacity: 1 };
    // Brighter the more of the group's target this head got (at least a little, so any work shows).
    return { color: STATUS_COLOR[g.status], opacity: 0.35 + 0.65 * Math.min(1, leaf.per_week / Math.max(1, g.max)) };
  };
  const half = (mirror: boolean) => (
    <g transform={mirror ? 'translate(200,0) scale(-1,1)' : undefined}>
      {BASE.map((d, i) => <path key={i} d={d} fill="#18181b" />)}
      {regions.map(([key, d], i) => {
        const f = fill(key);
        const group = leaves[key]?.group;
        const on = group !== undefined && group === selected;
        return (
          <path key={i} d={d} fill={f.color} fillOpacity={f.opacity} stroke={on ? '#f5f5f5' : '#0a0a0a'} strokeWidth={on ? 1.4 : 0.8}
            className="cursor-pointer" onClick={() => group && onSelect(group)}>
            <title>{key.replace(/_/g, ' ')}</title>
          </path>
        );
      })}
    </g>
  );
  return (
    <figure className="flex-1 min-w-0">
      <svg viewBox="40 0 120 440" className="w-full h-auto max-h-[420px]" role="img" aria-label={`${label} of the body`}>
        <ellipse cx={100} cy={28} rx={16} ry={20} fill="#18181b" />
        <path d="M92,46 L108,46 L109,60 L91,60 Z" fill="#18181b" />
        <ellipse cx={48} cy={240} rx={7} ry={13} fill="#18181b" />
        <ellipse cx={152} cy={240} rx={7} ry={13} fill="#18181b" />
        {half(false)}
        {half(true)}
      </svg>
      <figcaption className="text-center text-xs text-neutral-500 mt-1">{label}</figcaption>
    </figure>
  );
}

/** Front and back, each muscle coloured by its group's status and shaded by how much of the
 *  group's target it got. Tapping a muscle selects its group. */
export function BodyMap(props: BodyMapProps) {
  return (
    <div className="flex gap-2">
      <Figure {...props} regions={FRONT} label="Front" />
      <Figure {...props} regions={BACK} label="Back" />
    </div>
  );
}
