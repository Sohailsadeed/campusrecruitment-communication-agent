"""Utterance segmentation + transcription helper for the interview rounds' live STT.

Pure numpy, no LiveKit, so it is unit-tested without a room or a model. Audio is 16 kHz mono
float32. An utterance ends after `silence_s` of quiet following at least `min_speech_s` of
speech, or when it reaches `max_s` (long answers are cut so text keeps arriving).
"""
from __future__ import annotations

import io
import tempfile
import wave
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

TOPIC = "transcript"
SR = 16000
FRAME_S = 0.03

Utterance = Tuple[np.ndarray, float, float]  # audio, start_sec, end_sec


class UtteranceSegmenter:
    def __init__(self, silence_s: float = 0.9, max_s: float = 20.0, min_speech_s: float = 0.3,
                 pre_roll_s: float = 0.3, floor_dbfs: float = -50.0, margin_db: float = 12.0) -> None:
        self.frame = int(FRAME_S * SR)
        self.silence_frames = max(1, int(silence_s / FRAME_S))
        self.max_frames = int(max_s / FRAME_S)
        self.min_speech_frames = max(1, int(min_speech_s / FRAME_S))
        self.pre_roll = int(pre_roll_s / FRAME_S)
        self.floor_dbfs, self.margin_db = floor_dbfs, margin_db
        self.noise_db = floor_dbfs
        self._carry = np.zeros(0, dtype=np.float32)
        self._frames: List[np.ndarray] = []
        self._pre: List[np.ndarray] = []
        self._speech = 0
        self._quiet = 0
        self._t = 0.0  # seconds consumed
        self._start = 0.0

    def _is_speech(self, f: np.ndarray) -> bool:
        db = 20 * np.log10(float(np.sqrt(np.mean(f * f))) + 1e-9)
        speech = db > max(self.floor_dbfs, self.noise_db + self.margin_db)
        if not speech:  # track the noise floor slowly
            self.noise_db = 0.95 * self.noise_db + 0.05 * db
        return speech

    def push(self, pcm: np.ndarray) -> List[Utterance]:
        x = np.concatenate([self._carry, np.asarray(pcm, dtype=np.float32).reshape(-1)])
        n = len(x) // self.frame
        self._carry = x[n * self.frame:]
        out: List[Utterance] = []
        for i in range(n):
            f = x[i * self.frame:(i + 1) * self.frame]
            t0 = self._t
            self._t += FRAME_S
            sp = self._is_speech(f)
            if not self._frames:
                if sp:
                    self._frames = self._pre + [f]
                    self._start = max(0.0, t0 - FRAME_S * len(self._pre))
                    self._speech, self._quiet, self._pre = 1, 0, []
                else:
                    self._pre = (self._pre + [f])[-self.pre_roll:] if self.pre_roll else []
                continue
            self._frames.append(f)
            if sp:
                self._speech += 1
                self._quiet = 0
            else:
                self._quiet += 1
            if (self._quiet >= self.silence_frames) or len(self._frames) >= self.max_frames:
                u = self._close()
                if u is not None:
                    out.append(u)
        return out

    def _close(self) -> Optional[Utterance]:
        frames, speech = self._frames, self._speech
        self._frames, self._speech, self._quiet = [], 0, 0
        if speech < self.min_speech_frames:
            return None
        audio = np.concatenate(frames)
        return audio, self._start, self._start + len(audio) / SR

    def flush(self) -> Optional[Utterance]:
        if self._carry.size and self._frames:
            self._frames.append(self._carry)
        self._carry = np.zeros(0, dtype=np.float32)
        return self._close() if self._frames else None


def wav_bytes(pcm: np.ndarray, sr: int = SR) -> bytes:
    pcm16 = (np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


def transcribe_pcm(stt, pcm: np.ndarray) -> str:
    """Write one utterance to a temp WAV and run the STT adapter on it."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav_bytes(pcm))
        path = Path(f.name)
    try:
        return (stt.transcribe(path).text or "").strip()
    finally:
        path.unlink(missing_ok=True)
