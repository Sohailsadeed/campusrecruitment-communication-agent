from __future__ import annotations

from pathlib import Path
from typing import Optional, Protocol, Sequence

from app.jam_v3.contracts import Transcript


class SpeechToText(Protocol):
    name: str

    def transcribe(self, wav_path: Path, *, keyterms: Optional[Sequence[str]] = None) -> Transcript:
        """Transcribe a 16 kHz mono WAV and return word-level timestamps."""
        ...
