import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  getJamV3,
  getJamV3Progress,
  getJamV3Windows,
  type JamDimension,
  type JamV3Result,
  type JamV3Window,
} from "../../api/jamV3";

export interface JamV3Update {
  /** Every dimension scored so far (final once `result` is set). */
  dimensions: Partial<Record<JamDimension, number>>;
  result: JamV3Result | null;
  windows: JamV3Window[];
}

const DIMS: { key: JamDimension; label: string }[] = [
  { key: "fluency", label: "Fluency" },
  { key: "pace", label: "Pace" },
  { key: "pausing", label: "Pausing" },
  { key: "sustain", label: "Sustained speech" },
  { key: "prosody", label: "Prosody" },
  { key: "confidence", label: "Confidence" },
  { key: "content", label: "Content" },
];

const POLL_MS = 1500;
const POLL_LIMIT = 120; // ~3 min: the v3 job runs after the LiveKit egress file is written

const STAGE_TEXT: Record<string, string> = {
  started: "Listening to your recording…",
  speech: "Checking your voice…",
  voice: "Checking what you said…",
};

function tone(v: number | null | undefined): string {
  if (v == null) return "bg-surface-container-highest";
  if (v >= 80) return "bg-tertiary";
  if (v >= 60) return "bg-primary";
  return "bg-rose-400";
}

/** Window "trouble" score for the timeline: pauses, fillers, freezes, pace extremes. */
function trouble(w: JamV3Window): number {
  const m = w.metrics || {};
  const wpm = Number(m.wpm ?? 0);
  let t = 0;
  t += Number(m.fillers ?? 0) * 18 + Number(m.repeats ?? 0) * 12;
  t += Number(m.hesitation_pauses ?? 0) * 15 + Number(m.freezes ?? 0) * 35;
  if (Number(m.n_words ?? 0) > 0 && (wpm < 90 || wpm > 190)) t += 20;
  return Math.min(100, t);
}

/** One dimension tile; a missing value shows as "calculating" until the job scores it, and as
 * "not measured" once the result is final (e.g. the affect model was unavailable). */
function DimCard({ label, value, final = false, children }: { label: string; value: number | null | undefined; final?: boolean; children?: ReactNode }) {
  const pending = value == null && !final;
  if (value == null && final) {
    return (
      <div className="rounded-lg bg-surface-container p-4 flex flex-col gap-2">
        <div className="flex justify-between text-sm">
          <span className="text-on-surface font-semibold">{label}</span>
          <span className="text-outline">not measured</span>
        </div>
        <div className="h-2 rounded-full bg-surface-container-highest" />
        {children}
      </div>
    );
  }
  return (
    <div className="rounded-lg bg-surface-container p-4 flex flex-col gap-2">
      <div className="flex justify-between text-sm">
        <span className="text-on-surface font-semibold">{label}</span>
        <span className={pending ? "text-outline animate-pulse" : "text-on-surface"}>
          {pending ? "calculating…" : value!.toFixed(0)}
        </span>
      </div>
      <div className="h-2 rounded-full bg-surface-container-highest overflow-hidden">
        <div
          className={`h-full transition-all duration-700 ${pending ? "w-1/3 animate-pulse bg-outline-variant/40" : tone(value)}`}
          style={pending ? undefined : { width: `${Math.max(0, Math.min(100, value!))}%` }}
        />
      </div>
      {children}
    </div>
  );
}

function fmt(s: number): string {
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return `${m}:${r.toString().padStart(2, "0")}`;
}

interface Props {
  sessionId: number;
  /** True when the session was recorded over LiveKit, so a v3 result is expected and worth polling for. */
  expectV3: boolean;
  /** Called on every poll with the dimensions scored so far, then once with the final result. */
  onUpdate?: (u: JamV3Update) => void;
}

export default function JamV3Panel({ sessionId, expectV3, onUpdate }: Props) {
  const [result, setResult] = useState<JamV3Result | null>(null);
  const [windows, setWindows] = useState<JamV3Window[]>([]);
  const [partial, setPartial] = useState<Partial<Record<JamDimension, number>>>({});
  const [stage, setStage] = useState<string | null>(null);
  const [polls, setPolls] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async (n: number) => {
      try {
        const r = await getJamV3(sessionId);
        if (cancelled) return;
        if (r) {
          const ws = await getJamV3Windows(sessionId);
          if (cancelled) return;
          setResult(r);
          setWindows(ws);
          const dims = Object.fromEntries(
            Object.entries(r.dimensions).filter(([, v]) => v != null)
          ) as Partial<Record<JamDimension, number>>;
          onUpdate?.({ dimensions: dims, result: r, windows: ws });
          return;
        }
        // Not final yet: show whatever dimensions the job has scored so far.
        const p = expectV3 ? await getJamV3Progress(sessionId).catch(() => null) : null;
        if (cancelled) return;
        if (p) {
          setPartial(p.dimensions ?? {});
          setStage(p.stage);
          onUpdate?.({ dimensions: p.dimensions ?? {}, result: null, windows: [] });
          if (p.stage === "failed") return;
        }
        setPolls(n);
        if (expectV3 && n < POLL_LIMIT) timer = setTimeout(() => tick(n + 1), POLL_MS);
      } catch (e: any) {
        if (!cancelled) setError(e?.message ?? "Failed to load JAM v3 result");
      }
    };
    tick(0);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
    // onUpdate is a callback from the parent; re-polling when it changes identity is not wanted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, expectV3]);

  const evidenceIdx = useMemo(() => {
    const out = new Map<number, string[]>();
    Object.entries(result?.evidence ?? {}).forEach(([dim, ids]) =>
      (ids ?? []).forEach((i) => out.set(i, [...(out.get(i) ?? []), dim]))
    );
    return out;
  }, [result]);

  if (!result) {
    if (!expectV3 || error) return null;
    const status =
      stage === "failed"
        ? "We couldn't finish the analysis for this recording."
        : polls >= POLL_LIMIT
        ? "Your report is taking longer than usual. Refresh in a minute."
        : STAGE_TEXT[stage ?? "started"] ?? "Analysing your speech…";
    return (
      <section className="rounded-xl border border-outline-variant/30 bg-surface-container-low shadow-xl p-6 sm:p-8 flex flex-col gap-5">
        <div className="flex items-center gap-3 text-sm text-outline">
          {stage !== "failed" && <span className="w-2 h-2 rounded-full bg-tertiary animate-pulse" />}
          {status}
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
          {DIMS.map(({ key, label }) => (
            <DimCard key={key} label={label} value={partial[key]} />
          ))}
        </div>
      </section>
    );
  }

  const narrative = result.narrative;
  const sel = windows.find((w) => w.idx === selected) ?? null;
  const total = windows.length ? windows[windows.length - 1].end_s : 0;

  return (
    <section className="rounded-xl border border-outline-variant/30 bg-surface-container-low shadow-xl p-6 sm:p-8 flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-label-caps text-[11px] uppercase tracking-wider text-outline font-semibold">
            JAM v3 · {result.pipeline ?? "v3"} · STT {result.providers.stt ?? "?"} · LLM {result.providers.llm ?? "?"}
          </p>
          <h2 className="text-xl font-bold text-on-surface mt-1">Six-dimension breakdown</h2>
        </div>
        <div className="text-right">
          <div className="text-4xl font-bold text-on-surface">{result.overall?.toFixed(0) ?? "–"}</div>
          {result.legacy_score != null && (
            <div className="text-xs text-outline">legacy JAM score {result.legacy_score.toFixed(0)}</div>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
        {DIMS.map(({ key, label }) => (
          <DimCard key={key} label={label} value={result.dimensions[key]} final>
            {(result.evidence?.[key]?.length ?? 0) > 0 && (
              <div className="flex gap-1 flex-wrap">
                {result.evidence![key]!.map((i) => (
                  <button
                    key={i}
                    onClick={() => setSelected(i)}
                    className="text-[10px] px-1.5 py-0.5 rounded bg-surface-container-high text-outline hover:text-on-surface"
                  >
                    w{i}
                  </button>
                ))}
              </div>
            )}
          </DimCard>
        ))}
      </div>

      {narrative && (
        <div className="flex flex-col gap-3">
          <p className="text-on-surface leading-relaxed">{narrative.summary}</p>
          {narrative.strengths.length > 0 && (
            <ul className="text-sm text-on-surface-variant list-disc pl-5">
              {narrative.strengths.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          )}
          {narrative.improvements.length > 0 && (
            <div className="grid md:grid-cols-3 gap-3">
              {narrative.improvements.map((imp, i) => (
                <div key={i} className="rounded-lg bg-surface-container p-3 text-sm">
                  <div className="font-label-caps text-[10px] uppercase tracking-wider text-tertiary font-semibold">
                    {imp.dimension}
                  </div>
                  <div className="text-on-surface font-semibold mt-1">{imp.issue}</div>
                  <div className="text-on-surface-variant mt-1">{imp.drill}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {windows.length > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex justify-between text-xs text-outline">
            <span>5 s windows (2.5 s hop) · taller = more trouble · tap one</span>
            <span>{fmt(total)}</span>
          </div>
          <div className="flex items-end gap-[2px] h-20">
            {windows.map((w) => {
              const t = trouble(w);
              const flagged = evidenceIdx.has(w.idx);
              return (
                <button
                  key={w.idx}
                  title={`${fmt(w.start_s)}–${fmt(w.end_s)}`}
                  onClick={() => setSelected(w.idx)}
                  className={`flex-1 rounded-t ${selected === w.idx ? "ring-2 ring-on-surface" : ""} ${
                    flagged ? "bg-rose-400" : t > 30 ? "bg-primary" : "bg-tertiary/60"
                  }`}
                  style={{ height: `${Math.max(8, t)}%` }}
                />
              );
            })}
          </div>
          {sel && (
            <div className="rounded-lg bg-surface-container p-4 text-sm flex flex-col gap-2">
              <div className="flex justify-between text-outline text-xs">
                <span>
                  Window {sel.idx} · {fmt(sel.start_s)}–{fmt(sel.end_s)}
                </span>
                {evidenceIdx.get(sel.idx) && <span>evidence for {evidenceIdx.get(sel.idx)!.join(", ")}</span>}
              </div>
              <p className="text-on-surface">“{sel.metrics.text || "(silence)"}”</p>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-on-surface-variant">
                <span>{Number(sel.metrics.wpm ?? 0).toFixed(0)} wpm</span>
                <span>fillers {sel.metrics.fillers ?? 0}</span>
                <span>repeats {sel.metrics.repeats ?? 0}</span>
                <span>longest pause {Number(sel.metrics.longest_pause_s ?? 0).toFixed(1)} s</span>
                {sel.metrics.pitch_std_hz != null && <span>pitch SD {Number(sel.metrics.pitch_std_hz).toFixed(0)} Hz</span>}
                {sel.metrics.confidence_score != null && (
                  <span>confidence {Number(sel.metrics.confidence_score).toFixed(0)}</span>
                )}
                {sel.metrics.nervousness_score != null && (
                  <span>nervousness {Number(sel.metrics.nervousness_score).toFixed(0)}</span>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {result.stages && Object.values(result.stages).some((s) => s.startsWith("unavailable")) && (
        <p className="text-xs text-outline">
          Some stages were unavailable:{" "}
          {Object.entries(result.stages)
            .filter(([, s]) => s.startsWith("unavailable"))
            .map(([k]) => k)
            .join(", ")}
        </p>
      )}
    </section>
  );
}
