import { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { getPlacementReadiness, getProgressSummary, type PlacementReadinessResponse } from "../api/analysis";
import { listSessions } from "../api/sessions";
import type { ProgressSummary } from "../types";
import { computeStreakDays } from "../lib/liveStats";

export interface LiveStats {
  summary: ProgressSummary | null;
  readiness: PlacementReadinessResponse | null;
  streakDays: number;
  loaded: boolean;
}

/** Real progress numbers for the signed-in user; every field is empty until the API answers. */
export function useLiveStats(enabled = true): LiveStats {
  const [state, setState] = useState<LiveStats>({ summary: null, readiness: null, streakDays: 0, loaded: false });

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    Promise.allSettled([getProgressSummary(), getPlacementReadiness(), listSessions()]).then(([s, r, l]) => {
      if (!alive) return;
      setState({
        summary: s.status === "fulfilled" ? s.value : null,
        readiness: r.status === "fulfilled" ? r.value : null,
        streakDays: l.status === "fulfilled" ? computeStreakDays(l.value.map((x) => x.created_at)) : 0,
        loaded: true,
      });
    });
    return () => {
      alive = false;
    };
  }, [enabled]);

  return state;
}

/** Polls the backend /health endpoint; null until the first answer. */
export function useBackendHealth(intervalMs = 30000): boolean | null {
  const [online, setOnline] = useState<boolean | null>(null);
  useEffect(() => {
    let alive = true;
    const check = () =>
      apiClient
        .get("/health", { timeout: 5000 })
        .then(() => alive && setOnline(true))
        .catch(() => alive && setOnline(false));
    check();
    const id = window.setInterval(check, intervalMs);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [intervalMs]);
  return online;
}

export type DeviceState = "granted" | "denied" | "prompt" | "unknown";

/** Browser permission state for the mic and camera, without opening either device. */
export function useDevicePermissions(): { mic: DeviceState; camera: DeviceState } {
  const [state, setState] = useState<{ mic: DeviceState; camera: DeviceState }>({ mic: "unknown", camera: "unknown" });
  useEffect(() => {
    const perms = (navigator as Navigator & { permissions?: Permissions }).permissions;
    if (!perms?.query) return;
    const ask = (name: string) =>
      perms
        .query({ name: name as PermissionName })
        .then((p) => p.state as DeviceState)
        .catch(() => "unknown" as DeviceState);
    Promise.all([ask("microphone"), ask("camera")]).then(([mic, camera]) => setState({ mic, camera }));
  }, []);
  return state;
}
