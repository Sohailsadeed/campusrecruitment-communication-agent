"""LiveKit Agents worker: live telemetry for the JAM round.

Joins `jam-<session_id>` rooms on explicit dispatch (agent_name=jam-telemetry, set in the
join token), subscribes to the candidate's microphone at 16 kHz mono, and every 2.5 s scores
the last 5 s with audEERING + Parselmouth, publishing JSON on data topic `telemetry`.

Run (from backend/):  python -m agents.jam_telemetry_agent dev
Env: LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET (read by livekit-agents).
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

from app.jam_v3.livekit.tokens import AGENT_NAME  # noqa: E402
from app.jam_v3.system1 import TOPIC as S1_TOPIC  # noqa: E402
from app.jam_v3.telemetry import TOPIC, TelemetryEngine, encode, int16_to_float  # noqa: E402

logger = logging.getLogger("jam-telemetry")


def _analyzers():
    from app.services.emotion import analyze_audio_chunk
    from app.services.prosody import analyze_prosody_chunk

    return analyze_audio_chunk, analyze_prosody_chunk


def _session_topic(session_id: int) -> str:
    try:
        from app.database.engine import SessionLocal
        from app.models import SessionModel as DbSession

        db = SessionLocal()
        try:
            row = db.get(DbSession, session_id)
            return (row.title or "") if row else ""
        finally:
            db.close()
    except Exception as exc:
        logger.debug("topic lookup failed: %s", exc)
        return ""


def _make_coach(session_id: int):
    """System-1 live coach, on unless JAM_SYSTEM1=0. Returns None if STT/LLM can't be built."""
    if os.getenv("JAM_SYSTEM1", "1") == "0":
        return None
    try:
        from app.jam_v3.llm import get_llm
        from app.jam_v3.stt import get_stt
        from app.jam_v3.system1 import System1Coach

        try:
            llm = get_llm()
        except Exception:
            llm = None
        window_s = float(os.getenv("JAM_SYSTEM1_WINDOW_S", "10"))
        hop_s = float(os.getenv("JAM_SYSTEM1_HOP_S", "5"))
        pause_s = float(os.getenv("JAM_SYSTEM1_PAUSE_S", "2"))
        return System1Coach(stt=get_stt(), llm=llm, topic=_session_topic(session_id),
                            window_s=window_s, hop_s=hop_s, pause_s=pause_s)
    except Exception as exc:
        logger.warning("system1 disabled: %s", exc)
        return None


def _buffer_point(session_id: int, payload: dict) -> None:
    try:
        from app.services.emotion import buffer_emotion_point

        point = {k: payload[k] for k in ("start_sec", "end_sec", "confidence", "nervousness", "composure",
                                          "arousal", "valence", "dominance", "pitch_hz", "hnr_db", "jitter_pct",
                                          "shimmer_pct", "delivery_style", "is_speaking")}
        point["weight"] = 2.5
        buffer_emotion_point(session_id, point)
    except Exception as exc:  # telemetry must never crash the room
        logger.debug("buffer_emotion_point failed: %s", exc)


async def _run_track(ctx: JobContext, track: rtc.Track, session_id: int) -> None:
    emotion, prosody = _analyzers()
    engine = TelemetryEngine(emotion=emotion, prosody=prosody)
    busy = False
    coach = await asyncio.to_thread(_make_coach, session_id)
    coach_busy = False
    last: dict = {}
    stream = rtc.AudioStream(track, sample_rate=16000, num_channels=1)

    async def coach_step() -> None:
        nonlocal coach_busy
        try:
            audio, start = coach.take()
            out = await asyncio.to_thread(coach.step, audio, start, dict(last))
            out["session_id"] = session_id
            await ctx.room.local_participant.publish_data(encode(out), topic=S1_TOPIC, reliable=True)
        except Exception as exc:
            logger.warning("system1 step failed: %s", exc)
        finally:
            coach_busy = False

    async def score() -> None:
        nonlocal busy
        try:
            payload = await asyncio.to_thread(engine.compute)
            if payload:
                last.update(payload)
                payload["session_id"] = session_id
                await ctx.room.local_participant.publish_data(encode(payload), topic=TOPIC, reliable=False)
                await asyncio.to_thread(_buffer_point, session_id, payload)
        except Exception as exc:
            logger.warning("telemetry compute failed: %s", exc)
        finally:
            busy = False

    async for ev in stream:
        frame = ev.frame
        pcm = int16_to_float(np.frombuffer(frame.data, dtype=np.int16))
        engine.push(pcm)
        if coach is not None:
            coach.push(pcm)
            if coach.due() and not coach_busy:
                coach_busy = True
                asyncio.create_task(coach_step())
        # Skip a hop rather than queue work if the models are slower than real time.
        if engine.due() and not busy:
            busy = True
            asyncio.create_task(score())
    await stream.aclose()


async def entrypoint(ctx: JobContext) -> None:
    try:
        session_id = int(json.loads(ctx.job.metadata or "{}").get("session_id"))
    except (TypeError, ValueError):
        session_id = int(ctx.room.name.split("-")[-1]) if ctx.room.name.startswith("jam-") else 0
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    logger.info("joined %s for session %s", ctx.room.name, session_id)

    @ctx.room.on("track_subscribed")
    def _on_track(track: rtc.Track, pub: rtc.RemoteTrackPublication, participant: rtc.RemoteParticipant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.create_task(_run_track(ctx, track, session_id))


def prewarm(proc) -> None:
    from app.jam_v3.warmup import warm_models

    warm_models()  # weights + first CUDA inference, once per agent process


if __name__ == "__main__":
    # Each idle process holds its own copy of the model (~1.3 GB), so keep the pool small on an 8 GB GPU.
    idle = int(os.getenv("JAM_AGENT_IDLE_PROCS", "1"))
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm, agent_name=AGENT_NAME,
                              num_idle_processes=idle))
