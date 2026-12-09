// What each effort means for cardio and sports (the talk test), so ratings stay consistent: the
// cardio minutes, the estimate from hard runs (8+) and the easy-pace trend (4-5) all lean on them.
export const EFFORT_LABEL: Record<number, string> = {
  1: 'very light, barely moving',
  2: 'light, a stroll',
  3: 'light, breathing easily',
  4: 'easy, could talk in full sentences',
  5: 'steady, could still talk in sentences',
  6: 'moderate, talking in short sentences',
  7: 'hard, only a few words at a time',
  8: 'very hard, a word or two',
  9: 'near max, can’t talk',
  10: 'all-out, couldn’t go any harder',
};

export function effortHint(effort: number | null): string {
  return effort ? `${effort}: ${EFFORT_LABEL[effort]}` : '4–5 is easy (your pace trend), 7+ counts double, 8+ on a run gives a fitness estimate.';
}
