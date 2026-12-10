"""CPU fallback: wraps the existing faster-whisper service (app.services.transcription)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from app.jam_v3.contracts import Transcript, Word


class FasterWhisperSTT:
    name = "faster_whisper"

    def __init__(self, model_name: str = "base") -> None:
        self.model_name = model_name

    def transcribe(self, wav_path: Path, *, keyterms: Optional[Sequence[str]] = None) -> Transcript:
        from app.services.transcription import transcribe_audio

        r = transcribe_audio(Path(wav_path), model_name=self.model_name)
        words = [
            Word(str(w.get("word", w.get("text", ""))).strip(), float(w.get("start", 0)), float(w.get("end", 0)), w.get("probability"))
            for w in (r.get("words") or [])
        ]
        return Transcript(text=r.get("text", ""), words=words, provider=self.name, model=self.model_name)
