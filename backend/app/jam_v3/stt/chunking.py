"""Split 16-bit PCM WAV into chunks no longer than max_s, cutting at the quietest point
near the limit so a word is not cut in half. Pure numpy + stdlib wave."""
from __future__ import annotations

import io
import wave
from dataclasses import dataclass
from typing import List

import numpy as np


@dataclass
class Chunk:
    offset_s: float
    duration_s: float
    wav_bytes: bytes


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("expected 16-bit PCM WAV")
        sr, ch = w.getframerate(), w.getnchannels()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1).astype(np.int16)
    return pcm, sr


def write_wav(pcm: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.astype(np.int16).tobytes())
    return buf.getvalue()


def _quietest_cut(pcm: np.ndarray, sr: int, lo: int, hi: int, frame_ms: int = 20) -> int:
    """Sample index of the lowest-energy frame in [lo, hi)."""
    frame = max(1, sr * frame_ms // 1000)
    seg = pcm[lo:hi].astype(np.float32)
    n = len(seg) // frame
    if n == 0:
        return hi
    energy = (seg[: n * frame].reshape(n, frame) ** 2).mean(axis=1)
    return lo + int(np.argmin(energy)) * frame + frame // 2


def split_wav(data: bytes, max_s: float = 29.0, search_s: float = 6.0) -> List[Chunk]:
    """max_s stays under Sarvam's 30 s REST cap with margin; the cut is searched in the
    last search_s seconds of each chunk."""
    pcm, sr = read_wav(data)
    total = len(pcm)
    max_n, search_n = int(max_s * sr), int(search_s * sr)
    chunks: List[Chunk] = []
    start = 0
    while start < total:
        if total - start <= max_n:
            end = total
        else:
            hi = start + max_n
            end = _quietest_cut(pcm, sr, max(start + 1, hi - search_n), hi)
        chunks.append(Chunk(start / sr, (end - start) / sr, write_wav(pcm[start:end], sr)))
        start = end
    return chunks
