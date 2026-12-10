import type { System1Nudge } from "../../hooks/useLiveKitTelemetry";

const TONE: Record<string, string> = {
  on_track: "border-emerald-300 bg-emerald-50 text-emerald-800",
  keep_talking: "border-amber-300 bg-amber-50 text-amber-800",
  speed_up: "border-amber-300 bg-amber-50 text-amber-800",
  slow_down: "border-amber-300 bg-amber-50 text-amber-800",
  fewer_fillers: "border-amber-300 bg-amber-50 text-amber-800",
  steady: "border-sky-300 bg-sky-50 text-sky-800",
  back_to_topic: "border-rose-300 bg-rose-50 text-rose-800",
};

const LABEL: Record<string, string> = {
  on_track: "On track",
  keep_talking: "Keep talking",
  speed_up: "Speed up",
  slow_down: "Slow down",
  fewer_fillers: "Fewer fillers",
  steady: "Stay steady",
  back_to_topic: "Off topic",
};

/** Live System-1 coach line (JAM v3, LiveKit only). One nudge per ~5 s window. */
export default function System1Hud({ nudge }: { nudge: System1Nudge | null }) {
  if (!nudge) {
    return (
      <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
        Live coach starts after the first 5 seconds.
      </div>
    );
  }
  const tone = TONE[nudge.state] ?? TONE.on_track;
  return (
    <div className={`mt-3 rounded-lg border px-3 py-2 ${tone}`} aria-live="polite">
      <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide">
        <span>{LABEL[nudge.state] ?? nudge.state}</span>
        <span className="font-normal normal-case">
          {nudge.wpm} wpm · {nudge.fillers} filler{nudge.fillers === 1 ? "" : "s"}
        </span>
      </div>
      <div className="mt-1 text-sm font-medium">{nudge.nudge}</div>
    </div>
  );
}
