"""Deterministic STT for tests and CI: one word per 0.4 s of audio."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from app.jam_v3.contracts import Transcript, Word
from app.jam_v3.stt.chunking import read_wav

_VOCAB = ["so", "um", "i", "think", "that", "uh", "communication", "is", "really", "important"]


class FakeSTT:
    name = "fake"

    def transcribe(self, wav_path: Path, *, keyterms: Optional[Sequence[str]] = None) -> Transcript:
        pcm, sr = read_wav(Path(wav_path).read_bytes())
        dur = len(pcm) / sr
        n = int(dur / 0.4)
        words = [Word(_VOCAB[i % len(_VOCAB)], round(i * 0.4, 3), round(i * 0.4 + 0.3, 3), 1.0) for i in range(n)]
        return Transcript(" ".join(w.text for w in words), words, self.name, "fake", "en-IN", round(dur, 3))
