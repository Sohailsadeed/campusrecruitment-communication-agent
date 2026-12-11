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
        import os
        attn = os.getenv("CRISPER_ATTN", "eager")  # eager: word timestamps need cross-attention weights
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_id, torch_dtype=dtype, use_safetensors=True, attn_implementation=attn
        )
        model.to(dev).eval()
        model.generation_config.median_filter_width = 3
        proc = AutoProcessor.from_pretrained(model_id)
        _PIPE = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=proc.tokenizer,
            feature_extractor=proc.feature_extractor,
            chunk_length_s=30,
            batch_size=int(os.getenv("CRISPER_BATCH", "1")),  # 8 spilled past 8 GB VRAM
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
        import torch

        with torch.inference_mode():
            out = _pipeline(self.model_id, self.device)(str(wav_path), generate_kwargs={"num_beams": 1})
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        words = []
        for c in out.get("chunks", []):
            start, end = c.get("timestamp", (None, None))
            if start is None:
                continue
            words.append(Word(c["text"].strip(), float(start), float(end if end is not None else start)))
        return Transcript(text=out.get("text", "").strip(), words=words, provider=self.name, model=self.model_id)
