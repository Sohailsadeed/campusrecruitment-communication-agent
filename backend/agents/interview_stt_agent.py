"""LiveKit Agents worker: live speech-to-text for the Technical, HR and Guesstimate rounds.

Joins `iv-<round>-<session>` rooms on explicit dispatch (agent_name=interview-stt, set in the
join token), subscribes to the candidate's microphone at 16 kHz mono, cuts the stream into
utterances with a simple energy VAD, transcribes each utterance with the configured STT
adapter (STT_PROVIDER: sarvam saaras:v4 in dev, or crisper / faster_whisper), and publishes
final transcripts as JSON on data topic `transcript`:

    {"type": "final", "seq": 3, "text": "...", "start_sec": 12.4, "end_sec": 17.9}
    {"type": "done", "seq": 4}          # after the mic track is unpublished and flushed

Run (from backend/):  python agents/interview_stt_agent.py start
Env: LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET (read by livekit-agents), STT_PROVIDER.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import numpy as np
from livekit import rtc
from livekit.agents import AutoSubscribe, JobContext, WorkerOptions, cli

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.jam_v3.livekit.tokens import INTERVIEW_AGENT_NAME  # noqa: E402
from app.jam_v3.segmenter import SR, TOPIC, UtteranceSegmenter, transcribe_pcm  # noqa: E402
from app.jam_v3.telemetry import int16_to_float  # noqa: E402

logger = logging.getLogger("interview-stt")


def _encode(d: dict) -> bytes:
    return json.dumps(d, separators=(",", ":")).encode()


_streams: dict[str, rtc.AudioStream] = {}


async def _run_track(ctx: JobContext, track: rtc.Track, stt) -> None:
    seg = UtteranceSegmenter(
        silence_s=float(os.getenv("IV_STT_SILENCE_S", "0.9")),
        max_s=float(os.getenv("IV_STT_MAX_S", "20")),
    )
    seq = 0
    lock = asyncio.Lock()  # keep finals in order
    pending: set[asyncio.Task] = set()

    async def emit(audio: np.ndarray, start: float, end: float) -> None:
        nonlocal seq
        async with lock:
            try:
                text = await asyncio.to_thread(transcribe_pcm, stt, audio)
            except Exception as exc:
                logger.warning("stt failed: %s", exc)
                text = ""
            if text:
                seq += 1
                await ctx.room.local_participant.publish_data(
                    _encode({"type": "final", "seq": seq, "text": text,
                             "start_sec": round(start, 2), "end_sec": round(end, 2)}),
                    topic=TOPIC, reliable=True)

    stream = rtc.AudioStream(track, sample_rate=16000, num_channels=1)
    _streams[track.sid] = stream
    try:
        async for ev in stream:
            pcm = int16_to_float(np.frombuffer(ev.frame.data, dtype=np.int16))
            for utt in seg.push(pcm):
                t = asyncio.create_task(emit(*utt))
                pending.add(t)
                t.add_done_callback(pending.discard)
    finally:
        tail = seg.flush()
        if tail is not None:
            await emit(*tail)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        async with lock:
            try:
                await ctx.room.local_participant.publish_data(
                    _encode({"type": "done", "seq": seq + 1}), topic=TOPIC, reliable=True)
            except Exception as exc:
                logger.debug("done publish failed: %s", exc)
        _streams.pop(track.sid, None)
        try:
            await stream.aclose()
        except Exception:
            pass


async def entrypoint(ctx: JobContext) -> None:
    stt = ctx.proc.userdata.get("stt")
    if stt is None:
        from app.jam_v3.stt import get_stt

        stt = get_stt()
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    logger.info("joined %s (stt=%s)", ctx.room.name, getattr(stt, "name", type(stt).__name__))

    @ctx.room.on("track_subscribed")
    def _on_track(track: rtc.Track, pub: rtc.RemoteTrackPublication, participant: rtc.RemoteParticipant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.create_task(_run_track(ctx, track, stt))

    @ctx.room.on("track_unsubscribed")
    def _on_untrack(track: rtc.Track, pub: rtc.RemoteTrackPublication, participant: rtc.RemoteParticipant):
        # Mic stopped: end the AudioStream so _run_track flushes the last utterance and sends "done".
        st = _streams.get(track.sid)
        if st is not None:
            asyncio.create_task(st.aclose())


def prewarm(proc) -> None:
    """Build the STT adapter once per process (CrisperWhisper loads its weights here)."""
    from app.jam_v3.stt import get_stt

    stt = get_stt()
    if getattr(stt, "name", "") != "sarvam":  # local models: load weights now, not on the first answer
        try:
            transcribe_pcm(stt, np.zeros(SR // 2, dtype=np.float32))
        except Exception as exc:
            logger.warning("stt warmup failed: %s", exc)
    proc.userdata["stt"] = stt


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm, agent_name=INTERVIEW_AGENT_NAME,
                              initialize_process_timeout=float(os.getenv("IV_AGENT_INIT_TIMEOUT_S", "300")),
                              num_idle_processes=int(os.getenv("IV_AGENT_IDLE_PROCS", "1"))))
