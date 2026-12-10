"""Live telemetry for JAM v3: a 16 kHz ring buffer that, every `hop_s`, scores the last
`window_s` of audio and emits a small JSON payload (<1 KB) for LiveKit `publish_data`.

Pure and framework-free so it is unit-tested without LiveKit or ML models. Analyzers are
injected; in production they are the existing audEERING + Parselmouth services.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

import numpy as np

Analyzer = Callable[[np.ndarray], Dict[str, Any]]
TOPIC = "telemetry"


class RingBuffer:
    def __init__(self, seconds: float, sr: int = 16000) -> None:
        self.sr = sr
        self.size = int(seconds * sr)
        self.buf = np.zeros(self.size, dtype=np.float32)
        self.filled = 0
        self._pos = 0

    def push(self, x: np.ndarray) -> None:
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if x.size >= self.size:
            self.buf[:] = x[-self.size:]
            self._pos, self.filled = 0, self.size
            return
        end = self._pos + x.size
        if end <= self.size:
            self.buf[self._pos:end] = x
        else:
            k = self.size - self._pos
            self.buf[self._pos:] = x[:k]
            self.buf[: x.size - k] = x[k:]
        self._pos = end % self.size
        self.filled = min(self.size, self.filled + x.size)

    def latest(self) -> np.ndarray:
        """Chronological copy of the buffered audio."""
        if self.filled < self.size:
            return self.buf[: self.filled].copy()
        return np.concatenate([self.buf[self._pos:], self.buf[: self._pos]])


def int16_to_float(pcm: bytes | np.ndarray) -> np.ndarray:
    a = np.frombuffer(pcm, dtype=np.int16) if isinstance(pcm, (bytes, bytearray, memoryview)) else np.asarray(pcm)
    return a.astype(np.float32) / 32768.0


def _f(d: Dict[str, Any], k: str, default: float) -> float:
    v = d.get(k)
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def fuse(emotion: Dict[str, Any], prosody: Dict[str, Any]) -> Dict[str, Any]:
    """Same fusion as the v2 WebSocket path (60% affect confidence + 40% vocal stability
    while speaking) so the two transports show identical numbers."""
    conf = _f(emotion, "confidence_score", 50.0)
    stability = _f(prosody, "stability_score", 85.0)
    speaking = bool(prosody.get("is_speaking", True))
    return {
        "confidence": round(0.6 * conf + 0.4 * stability, 1) if speaking else round(conf, 1),
        "nervousness": round(_f(emotion, "nervousness_score", 50.0), 1),
        "composure": round(_f(emotion, "composure_score", 60.0), 1),
        "delivery_style": emotion.get("delivery_style") or "Steady & Measured",
        "arousal": round(_f(emotion, "arousal", 0.5), 3),
        "valence": round(_f(emotion, "valence", 0.5), 3),
        "dominance": round(_f(emotion, "dominance", 0.5), 3),
        "pitch_hz": round(_f(prosody, "mean_pitch_hz", 140.0), 1),
        "hnr_db": round(_f(prosody, "hnr_db", 15.0), 2),
        "jitter_pct": round(_f(prosody, "jitter_pct", 0.8), 3),
        "shimmer_pct": round(_f(prosody, "shimmer_pct", 3.0), 3),
        "stability_score": round(stability, 1),
        "is_speaking": speaking,
    }


@dataclass
class TelemetryEngine:
    emotion: Analyzer
    prosody: Analyzer
    window_s: float = 5.0
    hop_s: float = 2.5
    sr: int = 16000
    min_audio_s: float = 1.0

    def __post_init__(self) -> None:
        self.ring = RingBuffer(self.window_s, self.sr)
        self.total_samples = 0
        self._next_emit = int(self.hop_s * self.sr)

    @property
    def elapsed_s(self) -> float:
        return self.total_samples / self.sr

    def push(self, pcm16k: np.ndarray) -> None:
        self.ring.push(pcm16k)
        self.total_samples += int(np.asarray(pcm16k).size)

    def due(self) -> bool:
        return self.total_samples >= self._next_emit

    def compute(self) -> Optional[Dict[str, Any]]:
        """Score the latest window. Returns None if there isn't enough audio yet."""
        self._next_emit = self.total_samples + int(self.hop_s * self.sr)
        audio = self.ring.latest()
        if audio.size < self.min_audio_s * self.sr:
            return None
        t0 = time.perf_counter()
        try:
            emo = self.emotion(audio) or {}
        except Exception:
            emo = {}
        try:
            pro = self.prosody(audio) or {}
        except Exception:
            pro = {}
        out = fuse(emo, pro)
        end = round(self.elapsed_s, 2)
        out.update(
            start_sec=round(max(0.0, end - audio.size / self.sr), 2),
            end_sec=end,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
        )
        return out


def encode(payload: Dict[str, Any]) -> bytes:
    data = json.dumps(payload, separators=(",", ":")).encode()
    if len(data) > 1024:
        raise ValueError(f"telemetry payload too large: {len(data)} bytes")
    return data
