/** Pure helpers that turn real API data into the numbers the UI shows. */

/** Consecutive local days, ending today or yesterday, that have at least one take. */
export function computeStreakDays(isoDates: string[], now: Date = new Date()): number {
  const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  const days = new Set(
    isoDates
      .map((s) => new Date(s))
      .filter((d) => !Number.isNaN(d.getTime()))
      .map(dayKey)
  );
  if (days.size === 0) return 0;
  const cursor = new Date(now);
  if (!days.has(dayKey(cursor))) cursor.setDate(cursor.getDate() - 1);
  let streak = 0;
  while (days.has(dayKey(cursor))) {
    streak += 1;
    cursor.setDate(cursor.getDate() - 1);
  }
  return streak;
}

/** Fillers per minute of speech, or null when nothing has been recorded. */
export function fillersPerMinute(totalFillers: number, totalSeconds: number): number | null {
  if (!totalSeconds || totalSeconds <= 0) return null;
  return Math.round((totalFillers / (totalSeconds / 60)) * 10) / 10;
}

/** Readiness label from how many of the 4 rounds are validated. */
export function readinessLabel(attempted: number, ready: number, total: number): string {
  if (!attempted) return "Getting started";
  return `${ready}/${total} rounds ready`;
}
