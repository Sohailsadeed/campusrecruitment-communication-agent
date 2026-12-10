import { useLiveKitTelemetry } from "./useLiveKitTelemetry";
import { useLiveTelemetryStream } from "./useLiveTelemetryStream";

/**
 * Media transport switch, fixed at build time: VITE_MEDIA_TRANSPORT=livekit uses the JAM v3
 * LiveKit path; anything else keeps the v2 MediaRecorder + WebSocket path.
 */
export const MEDIA_TRANSPORT =
  (import.meta.env.VITE_MEDIA_TRANSPORT as string | undefined) === "livekit" ? "livekit" : "ws";

export const useTelemetry =
  MEDIA_TRANSPORT === "livekit" ? useLiveKitTelemetry : useLiveTelemetryStream;
