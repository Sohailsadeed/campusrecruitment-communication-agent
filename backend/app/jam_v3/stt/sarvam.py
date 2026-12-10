"""Sarvam saaras:v4 REST adapter (dev/test STT).

API (verified against docs.sarvam.ai, 2026-12-10): POST https://api.sarvam.ai/speech-to-text,
header `api-subscription-key`, multipart `file`, form fields `model`, `mode`, `language_code`,
`timestamp_granularity=word` (saaras:v4 only; transcribe/codemix/verbatim/translit), `keyterms`
(JSON array, up to 50). REST accepts up to 30 s of audio per request.
"""
from __future__ import annotations

import json
import logging
import random
import time
from pathlib import Path
from typing import Callable, List, Optional, Sequence

import requests

from app.jam_v3.contracts import Transcript, Word
from app.jam_v3.stt.cache import TranscriptCache, audio_key
from app.jam_v3.stt.chunking import split_wav
from app.jam_v3.stt.ratelimit import TokenBucket

logger = logging.getLogger(__name__)

SARVAM_URL = "https://api.sarvam.ai/speech-to-text"
RETRY_STATUS = {429, 500, 502, 503, 504}


class SarvamError(RuntimeError):
    pass


class SarvamSTT:
    name = "sarvam"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "saaras:v4",
        mode: str = "verbatim",
        language_code: str = "en-IN",
        rate_per_minute: float = 60,
        cache: Optional[TranscriptCache] = None,
        max_retries: int = 5,
        timeout_s: float = 60,
        session: Optional[requests.Session] = None,
        bucket: Optional[TokenBucket] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise SarvamError("SARVAM_API_KEY is not set")
        self.api_key = api_key
        self.model, self.mode, self.language_code = model, mode, language_code
        self.cache = cache
        self.max_retries = max_retries
        self.timeout_s = timeout_s
        self.http = session or requests.Session()
        self.bucket = bucket or TokenBucket(rate_per_minute)
        self._sleep = sleep
        self.requests_made = 0

    # --- one REST call (≤30 s audio) -------------------------------------------------
    def _post(self, wav: bytes, keyterms: Optional[Sequence[str]]) -> dict:
        data = {
            "model": self.model,
            "mode": self.mode,
            "language_code": self.language_code,
            "timestamp_granularity": "word",
        }
        if keyterms:
            data["keyterms"] = json.dumps(list(keyterms)[:50])
        for attempt in range(self.max_retries + 1):
            self.bucket.acquire()
            self.requests_made += 1
            resp = self.http.post(
                SARVAM_URL,
                headers={"api-subscription-key": self.api_key},
                files={"file": ("chunk.wav", wav, "audio/wav")},
                data=data,
                timeout=self.timeout_s,
            )
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else 0.0
                except ValueError:
                    delay = 0.0
                delay = max(delay, min(30.0, 2 ** attempt)) + random.uniform(0, 0.5)
                logger.warning("Sarvam %s, retry %d in %.1fs", resp.status_code, attempt + 1, delay)
                self._sleep(delay)
                continue
            raise SarvamError(f"Sarvam STT failed: HTTP {resp.status_code}: {resp.text[:300]}")
        raise SarvamError("Sarvam STT: retries exhausted")

    @staticmethod
    def _words(payload: dict) -> List[Word]:
        out: List[Word] = []
        for w in payload.get("words") or []:
            text = (w.get("text") or "").strip()
            if not text:
                continue
            out.append(Word(text, float(w.get("start", 0.0)), float(w.get("end", 0.0))))
        return out

    # --- public ----------------------------------------------------------------------
    def transcribe(self, wav_path: Path, *, keyterms: Optional[Sequence[str]] = None) -> Transcript:
        data = Path(wav_path).read_bytes()
        key = audio_key(data, self.name, self.model, self.mode, self.language_code, ",".join(keyterms or []))
        if self.cache and (hit := self.cache.get(key)):
            return hit

        words: List[Word] = []
        texts: List[str] = []
        language: Optional[str] = None
        duration = 0.0
        for chunk in split_wav(data):
            payload = self._post(chunk.wav_bytes, keyterms)
            texts.append((payload.get("transcript") or "").strip())
            language = language or payload.get("language_code")
            words.extend(w.shifted(chunk.offset_s) for w in self._words(payload))
            duration = chunk.offset_s + chunk.duration_s

        t = Transcript(
            text=" ".join(x for x in texts if x),
            words=words,
            provider=self.name,
            model=self.model,
            language=language,
            duration_s=round(duration, 3),
            meta={"mode": self.mode, "chunks": len(texts), "word_timestamps": bool(words)},
        )
        if not words:
            # Docs say v4 returns words; one third-party source disagreed. Make it visible.
            logger.warning("Sarvam returned no word timestamps for %s", wav_path)
        if self.cache:
            self.cache.put(key, t)
        return t
