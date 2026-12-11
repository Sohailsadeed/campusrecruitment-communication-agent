import { useCallback, useEffect, useRef, useState } from "react";
import { LocalAudioTrack, Room, RoomEvent, Track } from "livekit-client";

import { getInterviewLiveKitToken, type InterviewRound } from "../api/livekit";

const TOPIC = "transcript";
const DONE_TIMEOUT_MS = 8000;

interface Options {
  round: InterviewRound;
  sessionId: number | null;
  /** Called once per final utterance, in order. */
  onFinal: (text: string) => void;
}

/**
 * Voice answers for the Technical / HR / Guesstimate studios. The microphone is published to a
 * LiveKit room (`iv-<round>-<session>`); the server-side `interview-stt` agent transcribes each
 * utterance and sends the text back on data topic "transcript". Replaces browser
 * SpeechRecognition. The room stays connected for the session; the mic is published only while
 * recording. `stop()` resolves after the agent has flushed the last utterance.
 */
export function useLiveKitTranscription({ round, sessionId, onFinal }: Options) {
  const [isConnected, setIsConnected] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const roomRef = useRef<Room | null>(null);
  const connectingRef = useRef<Promise<Room> | null>(null);
  const trackRef = useRef<LocalAudioTrack | null>(null);
  const doneRef = useRef<(() => void) | null>(null);
  const seenRef = useRef<number>(0);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;

  const disconnect = useCallback(() => {
    const room = roomRef.current;
    roomRef.current = null;
    connectingRef.current = null;
    trackRef.current = null;
    if (room) {
      room.removeAllListeners();
      room.disconnect(false).catch(() => {});
    }
    setIsConnected(false);
  }, []);

  // New session (or round) -> new room.
  useEffect(() => disconnect, [sessionId, round, disconnect]);

  const connect = useCallback(async (): Promise<Room> => {
    if (roomRef.current) return roomRef.current;
    if (connectingRef.current) return connectingRef.current;
    if (!sessionId) throw new Error("No active session");
    const decoder = new TextDecoder();
    const room = new Room({ adaptiveStream: false, dynacast: false });
    room
      .on(RoomEvent.DataReceived, (payload, _p, _k, topic) => {
        if (topic !== TOPIC) return;
        try {
          const d = JSON.parse(decoder.decode(payload));
          const seq = Number(d?.seq ?? 0);
          if (d?.type === "final" && typeof d.text === "string" && seq > seenRef.current) {
            seenRef.current = seq;
            onFinalRef.current(d.text);
          } else if (d?.type === "done") {
            doneRef.current?.();
          }
        } catch {
          // ignore malformed packets
        }
      })
      .on(RoomEvent.Connected, () => setIsConnected(true))
      .on(RoomEvent.Disconnected, () => {
        setIsConnected(false);
        if (roomRef.current === room) roomRef.current = null;
      })
      .on(RoomEvent.Reconnecting, () => setIsConnected(false))
      .on(RoomEvent.Reconnected, () => setIsConnected(true));

    const p = (async () => {
      const join = await getInterviewLiveKitToken(round, sessionId);
      await room.connect(join.url, join.token, { autoSubscribe: false });
      roomRef.current = room;
      return room;
    })();
    connectingRef.current = p;
    try {
      return await p;
    } finally {
      connectingRef.current = null;
    }
  }, [round, sessionId]);

  /** Publish the mic from `stream` (the caller owns the stream and stops it). */
  const start = useCallback(
    async (stream: MediaStream) => {
      setError(null);
      seenRef.current = 0; // the agent numbers finals per mic track
      const mic = stream.getAudioTracks()[0];
      if (!mic) throw new Error("No microphone track");
      try {
        const room = await connect();
        // userProvidedTrack=true: LiveKit must not stop the caller's track on unpublish.
        const track = new LocalAudioTrack(mic, undefined, true);
        await room.localParticipant.publishTrack(track, {
          source: Track.Source.Microphone,
          dtx: false,
          red: true,
        });
        trackRef.current = track;
        setIsTranscribing(true);
      } catch (err: any) {
        console.warn("[LiveKit STT] connect/publish failed:", err);
        setError("Could not connect to the voice service. Check your connection and try again.");
        throw err;
      }
    },
    [connect]
  );

  /** Unpublish the mic and wait for the agent's last transcript (or a timeout). */
  const stop = useCallback(async () => {
    const room = roomRef.current;
    const track = trackRef.current;
    trackRef.current = null;
    if (!room || !track) {
      setIsTranscribing(false);
      return;
    }
    const done = new Promise<void>((resolve) => {
      const t = setTimeout(resolve, DONE_TIMEOUT_MS);
      doneRef.current = () => {
        clearTimeout(t);
        resolve();
      };
    });
    try {
      await room.localParticipant.unpublishTrack(track, false);
    } catch (err) {
      console.warn("[LiveKit STT] unpublish failed:", err);
    }
    await done;
    doneRef.current = null;
    setIsTranscribing(false);
  }, []);

  return { start, stop, disconnect, isConnected, isTranscribing, error };
}
