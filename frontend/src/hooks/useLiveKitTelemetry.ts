import { useEffect, useRef, useState } from "react";
import { LocalAudioTrack, Room, RoomEvent, Track } from "livekit-client";

import { getLiveKitToken } from "../api/livekit";
import type { LiveTelemetryState } from "./useLiveTelemetryStream";

interface Props {
  stream: MediaStream | null;
  isRecording: boolean;
  sessionId?: number | null;
}

const TOPIC = "telemetry";

/**
 * JAM v3 media path: publish the shared microphone track to a LiveKit room and receive
 * telemetry from the `jam-telemetry` agent on data topic "telemetry". Same return shape as
 * useLiveTelemetryStream so the UI does not change. The camera track is never published or
 * stopped (face tracking keeps using it locally).
 */
export function useLiveKitTelemetry({ stream, isRecording, sessionId }: Props) {
  const [liveTelemetry, setLiveTelemetry] = useState<LiveTelemetryState | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<number>(
    () => sessionId || Date.now() % 10000000
  );
  const roomRef = useRef<Room | null>(null);

  useEffect(() => {
    if (!isRecording || !stream) {
      setIsConnected(false);
      return;
    }
    const mic = stream.getAudioTracks()[0];
    if (!mic) {
      console.warn("[LiveKit] No audio track in shared MediaStream");
      return;
    }

    const targetSessionId = sessionId || Date.now() % 10000000;
    setActiveSessionId(targetSessionId);
    let cancelled = false;
    const room = new Room({ adaptiveStream: false, dynacast: false });
    roomRef.current = room;
    const decoder = new TextDecoder();

    room
      .on(RoomEvent.DataReceived, (payload, _participant, _kind, topic) => {
        if (cancelled || topic !== TOPIC) return;
        try {
          const d = JSON.parse(decoder.decode(payload));
          if (typeof d?.confidence === "number") {
            setLiveTelemetry({
              confidence: d.confidence,
              nervousness: d.nervousness ?? 0,
              composure: d.composure ?? 0,
              delivery_style: d.delivery_style,
              arousal: d.arousal,
              valence: d.valence,
              dominance: d.dominance,
              pitch_hz: d.pitch_hz,
              hnr_db: d.hnr_db,
              jitter_pct: d.jitter_pct,
              shimmer_pct: d.shimmer_pct,
              stability_score: d.stability_score,
              is_speaking: d.is_speaking,
              latency_ms: d.latency_ms,
            });
          }
        } catch {
          // ignore malformed packets
        }
      })
      .on(RoomEvent.Connected, () => !cancelled && setIsConnected(true))
      .on(RoomEvent.Disconnected, () => setIsConnected(false))
      .on(RoomEvent.Reconnecting, () => setIsConnected(false))
      .on(RoomEvent.Reconnected, () => !cancelled && setIsConnected(true));

    (async () => {
      try {
        const join = await getLiveKitToken(targetSessionId);
        if (cancelled) return;
        await room.connect(join.url, join.token, { autoSubscribe: false });
        if (cancelled) return;
        // userProvidedTrack=true: LiveKit must not stop the shared track on unpublish.
        const track = new LocalAudioTrack(mic, undefined, true);
        await room.localParticipant.publishTrack(track, {
          source: Track.Source.Microphone,
          dtx: false, // keep silence frames so pause timing stays accurate
          red: true,
        });
      } catch (err) {
        console.warn("[LiveKit] connect/publish failed:", err);
        setIsConnected(false);
      }
    })();

    return () => {
      cancelled = true;
      roomRef.current = null;
      room.removeAllListeners();
      room.disconnect(false).catch(() => {});
      setIsConnected(false);
    };
  }, [isRecording, stream, sessionId]);

  return { liveTelemetry, isConnected, liveSessionId: activeSessionId };
}
