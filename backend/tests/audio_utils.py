import numpy as np

from app.jam_v3.stt.chunking import write_wav


def speechy_wav(seconds: float, sr: int = 16000, gaps_every: float = 4.0, gap_s: float = 0.3) -> bytes:
    """Tone with silent gaps every `gaps_every` seconds, so the splitter has quiet points."""
    t = np.arange(int(seconds * sr)) / sr
    pcm = (0.3 * 32767 * np.sin(2 * np.pi * 220 * t)).astype(np.int16)
    for g in np.arange(gaps_every, seconds, gaps_every):
        a, b = int(g * sr), int((g + gap_s) * sr)
        pcm[a:b] = 0
    return write_wav(pcm, sr)
