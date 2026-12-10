"""CrisperWhisper (production STT): verbatim transcription that keeps fillers, with accurate
word timestamps. Runs locally through transformers; loaded lazily so CI never imports torch."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Sequence

from app.jam_v3.contracts import Transcript, Word

_PIPE: Any = None


def _pipeline(model_id: str, device: Optional[str]):
    global _PIPE
    if _PIPE is None:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        dev = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        dtype = torch.float16 if dev.startswith("cuda") else torch.float32
        model = AutoModelForSpeechSeq2Seq.from_pretrained(model_id, torch_dtype=dtype, use_safetensors=True)
        model.to(dev)
        proc = AutoProcessor.from_pretrained(model_id)
        _PIPE = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=proc.tokenizer,
            feature_extractor=proc.feature_extractor,
            chunk_length_s=30,
            batch_size=8,
            return_timestamps="word",
            torch_dtype=dtype,
            device=dev,
        )
    return _PIPE


class CrisperWhisperSTT:
    name = "crisper"

    def __init__(self, model_id: str = "nyrahealth/CrisperWhisper", device: Optional[str] = None) -> None:
        self.model_id = model_id
        self.device = device

    def transcribe(self, wav_path: Path, *, keyterms: Optional[Sequence[str]] = None) -> Transcript:
        out = _pipeline(self.model_id, self.device)(str(wav_path))
        words = []
        for c in out.get("chunks", []):
            start, end = c.get("timestamp", (None, None))
            if start is None:
                continue
            words.append(Word(c["text"].strip(), float(start), float(end if end is not None else start)))
        return Transcript(text=out.get("text", "").strip(), words=words, provider=self.name, model=self.model_id)
