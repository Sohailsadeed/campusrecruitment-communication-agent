import { useEffect, useRef, useState } from "react";

export interface LiveTelemetryState {
  confidence: number;
  nervousness: number;
  composure: number;
  delivery_style?: string;
  arousal?: number;
  valence?: number;
  dominance?: number;
  pitch_hz?: number;
  hnr_db?: number;
  jitter_pct?: number;
  shimmer_pct?: number;
  stability_score?: number;
  is_speaking?: boolean;
  latency_ms?: number;
}

interface UseLiveTelemetryStreamProps {
  stream: MediaStream | null;
  isRecording: boolean;
  sessionId?: number | null;
}

interface UseLiveTelemetryStreamResult {
  liveTelemetry: LiveTelemetryState | null;
  isConnected: boolean;
  liveSessionId: number;
}

function resolveWsBase(): string {
  const custom =
    typeof localStorage !== "undefined"
      ? localStorage.getItem("speakflow_api_url")
      : null;
  const api =
    custom ||
    (import.meta.env.VITE_API_URL as string | undefined) ||
    "http://localhost:8000";

  try {
    const url = new URL(api, window.location.origin);
    const protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${url.host}`;
  } catch {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}`;
  }
}

export function useLiveTelemetryStream({
  stream,
  isRecording,
  sessionId,
}: UseLiveTelemetryStreamProps): UseLiveTelemetryStreamResult {
  const [liveTelemetry, setLiveTelemetry] = useState<LiveTelemetryState | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<number>(() => sessionId || Date.now() % 10000000);

  const wsRef = useRef<WebSocket | null>(null);
  const audioRecorderRef = useRef<MediaRecorder | null>(null);
  const cancelledRef = useRef(false);

  useEffect(() => {
    if (!isRecording || !stream) {
      if (wsRef.current) {
        try {
          wsRef.current.send("close");
          wsRef.current.close();
        } catch {}
        wsRef.current = null;
      }
      if (audioRecorderRef.current && audioRecorderRef.current.state !== "inactive") {
        try {
          audioRecorderRef.current.stop();
        } catch {}
        audioRecorderRef.current = null;
      }
      setIsConnected(false);
      return;
    }

    // Allocate fresh session ID for this recording run if not provided
    const targetSessionId = sessionId || (Date.now() % 10000000);
    setActiveSessionId(targetSessionId);
    cancelledRef.current = false;

    let ws: WebSocket | null = null;
    let audioRecorder: MediaRecorder | null = null;

    const startStreaming = async () => {
      try {
        const audioTracks = stream.getAudioTracks();
        if (audioTracks.length === 0) {
          console.warn("[LiveTelemetry] No audio track available in shared MediaStream");
          return;
        }

        // Shared audio-only stream (DO NOT call track.stop() on cleanup to protect camera stream!)
        const audioStream = new MediaStream(audioTracks);

        const wsUrl = `${resolveWsBase()}/ws/session/${targetSessionId}/emotion`;
        ws = new WebSocket(wsUrl);
        ws.binaryType = "arraybuffer";
        wsRef.current = ws;

        ws.onopen = () => {
          if (!cancelledRef.current) {
            setIsConnected(true);
          }
        };

        ws.onclose = () => {
          setIsConnected(false);
        };

        ws.onerror = (err) => {
          console.warn("[LiveTelemetry] WebSocket error:", err);
          setIsConnected(false);
        };

        ws.onmessage = (event) => {
          if (cancelledRef.current) return;
          try {
            const data = JSON.parse(event.data as string);
            if (typeof data?.confidence === "number") {
              setLiveTelemetry({
                confidence: data.confidence,
                nervousness: typeof data.nervousness === "number" ? data.nervousness : 0,
                composure: typeof data.composure === "number" ? data.composure : 0,
                delivery_style: data.delivery_style,
                arousal: data.arousal,
                valence: data.valence,
                dominance: data.dominance,
                pitch_hz: data.pitch_hz,
                hnr_db: data.hnr_db,
                jitter_pct: data.jitter_pct,
                shimmer_pct: data.shimmer_pct,
                stability_score: data.stability_score,
                is_speaking: data.is_speaking,
                latency_ms: data.latency_ms,
              });
            }
          } catch {
            // ignore non-json frames
          }
        };

        // Prefer opus audio webm for lightweight streaming slices
        const mimeCandidates = [
          "audio/webm;codecs=opus",
          "audio/webm",
          "audio/ogg;codecs=opus",
          "",
        ];
        const mimeType = mimeCandidates.find((m) => !m || MediaRecorder.isTypeSupported(m)) || "";

        audioRecorder = new MediaRecorder(audioStream, mimeType ? { mimeType } : undefined);
        audioRecorderRef.current = audioRecorder;

        audioRecorder.ondataavailable = (e) => {
          if (!e.data || e.data.size === 0) return;
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(e.data);
          }
        };

        // Emit 1.5-second slices
        audioRecorder.start(1500);
      } catch (err) {
        console.warn("[LiveTelemetry] Failed to initialize stream:", err);
        setIsConnected(false);
      }
    };

    startStreaming();

    return () => {
      cancelledRef.current = true;
      if (audioRecorder && audioRecorder.state !== "inactive") {
        try {
          audioRecorder.stop();
        } catch {}
      }
      audioRecorderRef.current = null;

      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        try {
          ws.send("close");
          ws.close();
        } catch {}
      }
      wsRef.current = null;
      setIsConnected(false);
    };
  }, [isRecording, stream, sessionId]);

  return {
    liveTelemetry,
    isConnected,
    liveSessionId: activeSessionId,
  };
}
