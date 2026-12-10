/** Single source of truth for JAM targets shown across the app. */
export const JAM_PACE = {
  min: 130,
  target: 140,
  max: 160,
} as const;

export const JAM_DURATION_S = 60;

export const paceBandLabel = `${JAM_PACE.min}-${JAM_PACE.max} WPM`;

export function paceVerdict(wpm: number): "slow" | "good" | "fast" | null {
  if (!wpm || wpm <= 0) return null;
  if (wpm < JAM_PACE.min) return "slow";
  if (wpm > JAM_PACE.max) return "fast";
  return "good";
}
