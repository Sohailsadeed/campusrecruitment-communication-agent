"""Audio prep for the post-session pipeline: decode to 16 kHz mono WAV and estimate SNR."""
from __future__ import annotations

import io
import subprocess
import wave
from pathlib import Path
from typing import Tuple

import numpy as np

SR = 16000


def to_wav16k(src: Path, dst: Path) -> Path:
    """Decode any container (egress OGG/Opus, webm) to 16 kHz mono PCM16 WAV with ffmpeg."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-ac", "1", "-ar", str(SR),
         "-c:a", "pcm_s16le", str(dst)],
        check=True,
    )
    return dst


def read_pcm(path: Path) -> Tuple[np.ndarray, int]:
    """Return float32 samples in [-1, 1] and the sample rate of a PCM16 WAV."""
    with wave.open(str(path), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        pcm = np.frombuffer(w.readframes(n), dtype=np.int16)
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    return (pcm.astype(np.float32) / 32768.0), sr


def write_pcm(samples: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def estimate_snr_db(samples: np.ndarray, sr: int, frame_ms: int = 20) -> float:
    """Crude SNR: loud-frame energy (90th pct) over quiet-frame energy (10th pct), in dB."""
    hop = max(1, int(sr * frame_ms / 1000))
    n = len(samples) // hop
    if n < 10:
        return 0.0
    e = (samples[: n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-12
    return round(float(10 * np.log10(np.percentile(e, 90) / np.percentile(e, 10))), 1)


def maybe_denoise(src: Path, snr_db: float, threshold_db: float = 20.0) -> Tuple[Path, bool]:
    """SNR-gated denoise hook. DNS64 is CC-BY-NC, so it stays off until the licence is settled:
    this returns the input unchanged and reports whether denoise *would* have run."""
    return src, snr_db < threshold_db
