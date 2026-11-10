"""Real-time affective and acoustic telemetry streaming WebSocket gateway.

Merges audEERING continuous emotion recognition (PAD dimensions) and
Praat-Parselmouth acoustic DSP (Pitch/F0, HNR, Jitter, Shimmer) to broadcast
sub-80ms live confidence needle telemetry to the client.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.emotion import (
    analyze_audio_chunk as analyze_emotion_chunk,
    buffer_emotion_point,
    drain_emotion_points,
)
from app.services.prosody import analyze_prosody_chunk

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Telemetry Stream"])

_CHUNK_SECONDS = 1.5


async def _handle_telemetry_ws(websocket: WebSocket, session_id: int) -> None:
    """Core WebSocket handler for full-duplex live telemetry streaming."""
    await websocket.accept()
    elapsed = 0.0
    logger.info(" Live telemetry WebSocket connected for session %s", session_id)

    try:
        while True:
            message = await websocket.receive()
            msg_type = message.get("type")

            if msg_type == "websocket.disconnect":
                break

            payload = message.get("bytes")
            if payload is None:
                text = (message.get("text") or "").strip().lower()
                if text == "ping":
                    await websocket.send_json({"type": "pong", "time": time.time()})
                    continue
                if text in {"close", "stop", "end"}:
                    break
                continue

            t0 = time.perf_counter()

            # Execute audEERING Emotion Inference and Praat DSP concurrently
            try:
                emotion_task = asyncio.to_thread(analyze_emotion_chunk, payload)
                prosody_task = asyncio.to_thread(analyze_prosody_chunk, payload)
                emotion_res, prosody_res = await asyncio.gather(emotion_task, prosody_task)
            except Exception as exc:
                logger.warning("Telemetry analysis error for session %s: %s", session_id, exc)
                emotion_res = {}
                prosody_res = {}

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

            # Extract Affective Dimensions (audEERING)
            emo_confidence = float(emotion_res.get("confidence_score", 50.0) or 50.0)
            nervousness = float(emotion_res.get("nervousness_score", 50.0) or 50.0)
            composure = float(emotion_res.get("composure_score", 60.0) or 60.0)
            delivery_style = emotion_res.get("delivery_style") or "Steady & Measured"
            arousal = float(emotion_res.get("arousal", 0.5) or 0.5)
            valence = float(emotion_res.get("valence", 0.5) or 0.5)
            dominance = float(emotion_res.get("dominance", 0.5) or 0.5)

            # Extract Acoustic Biomarkers (Praat DSP)
            pitch_hz = float(prosody_res.get("mean_pitch_hz", 140.0) or 140.0)
            pitch_std = float(prosody_res.get("pitch_std_hz", 20.0) or 20.0)
            hnr_db = float(prosody_res.get("hnr_db", 15.0) or 15.0)
            jitter_pct = float(prosody_res.get("jitter_pct", 0.8) or 0.8)
            shimmer_pct = float(prosody_res.get("shimmer_pct", 3.0) or 3.0)
            vocal_energy_db = float(prosody_res.get("vocal_energy_db", -30.0) or -30.0)
            prosody_stability = float(prosody_res.get("stability_score", 85.0) or 85.0)
            is_speaking = bool(prosody_res.get("is_speaking", True))

            # Live Confidence Fusion: 60% Affective Dominance/Valence + 40% Vocal Stability
            if is_speaking:
                composite_confidence = round(0.60 * emo_confidence + 0.40 * prosody_stability, 1)
            else:
                composite_confidence = round(emo_confidence, 1)

            start_sec = round(elapsed, 2)
            end_sec = round(elapsed + _CHUNK_SECONDS, 2)
            elapsed = end_sec

            # Buffer telemetry point for post-turn session analysis
            point = {
                "start_sec": start_sec,
                "end_sec": end_sec,
                "confidence": composite_confidence,
                "nervousness": nervousness,
                "composure": composure,
                "arousal": arousal,
                "valence": valence,
                "dominance": dominance,
                "pitch_hz": pitch_hz,
                "hnr_db": hnr_db,
                "jitter_pct": jitter_pct,
                "shimmer_pct": shimmer_pct,
                "vocal_energy_db": vocal_energy_db,
                "delivery_style": delivery_style,
                "is_speaking": is_speaking,
                "weight": _CHUNK_SECONDS,
            }

            try:
                await asyncio.to_thread(buffer_emotion_point, session_id, point)
            except Exception as exc:
                logger.debug("Telemetry buffer exception: %s", exc)

            # Broadcast back to client
            await websocket.send_json({
                "confidence": composite_confidence,
                "nervousness": nervousness,
                "composure": composure,
                "delivery_style": delivery_style,
                "arousal": arousal,
                "valence": valence,
                "dominance": dominance,
                "pitch_hz": pitch_hz,
                "hnr_db": hnr_db,
                "jitter_pct": jitter_pct,
                "shimmer_pct": shimmer_pct,
                "stability_score": prosody_stability,
                "is_speaking": is_speaking,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "latency_ms": latency_ms,
            })

    except WebSocketDisconnect:
        logger.info("Live telemetry WebSocket disconnected gracefully for session %s", session_id)
    except Exception as exc:
        logger.warning("Live telemetry WebSocket exception for session %s: %s", session_id, exc)
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


@router.websocket("/ws/session/{session_id}/emotion")
async def ws_session_emotion(websocket: WebSocket, session_id: int) -> None:
    """Primary WebSocket endpoint conforming to SpeakFlow client route contract."""
    await _handle_telemetry_ws(websocket, session_id)


@router.websocket("/ws/emotion/{session_id}")
async def ws_emotion_alias(websocket: WebSocket, session_id: int) -> None:
    """Alias WebSocket endpoint for emotion streaming."""
    await _handle_telemetry_ws(websocket, session_id)


@router.websocket("/ws/telemetry/{session_id}")
async def ws_telemetry_alias(websocket: WebSocket, session_id: int) -> None:
    """Unified telemetry WebSocket endpoint (Affective + Acoustic DSP)."""
    await _handle_telemetry_ws(websocket, session_id)


@router.get("/api/session/{session_id}/emotion")
async def get_session_emotion(session_id: int) -> Dict[str, Any]:
    """Retrieve all buffered real-time emotion and prosody telemetry for an active session."""
    points = drain_emotion_points(session_id)
    if not points:
        return {
            "session_id": session_id,
            "status": "empty",
            "summary": {
                "confidence_score": 50.0,
                "nervousness_score": 50.0,
                "composure_score": 60.0,
                "delivery_style": "Neutral",
            },
            "points_count": 0,
            "timeline": [],
        }

    conf_values = [p.get("confidence", 50.0) for p in points]
    nerv_values = [p.get("nervousness", 50.0) for p in points]
    comp_values = [p.get("composure", 60.0) for p in points]

    return {
        "session_id": session_id,
        "status": "ready",
        "summary": {
            "confidence_score": round(float(sum(conf_values) / len(conf_values)), 1),
            "nervousness_score": round(float(sum(nerv_values) / len(nerv_values)), 1),
            "composure_score": round(float(sum(comp_values) / len(comp_values)), 1),
            "delivery_style": points[-1].get("delivery_style", "Steady & Measured"),
        },
        "points_count": len(points),
        "timeline": points,
    }

