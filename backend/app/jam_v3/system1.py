"""System-1 live coach (SPEC-006 live): one short nudge per 5 s window during a JAM.

Each window: STT on the new 5 s of audio -> rule-based state (pace, fillers, silence, affect)
-> optional LLM line for topic drift and wording. Rules decide the state so the HUD stays
stable when the LLM is slow or down; the LLM only rewrites the nudge and flags off-topic.
Published on data topic ``system1`` (separate from ``telemetry`` so v2 clients ignore it).
"""
from __future__ import annotations

import io
import logging
import re
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from app.jam_v3.windows import FILLER_PHRASES, HESITATIONS

logger = logging.getLogger(__name__)

TOPIC = "system1"
SR = 16000

# state -> default nudge (shown when the LLM is off or fails)
NUDGES: Dict[str, str] = {
    "on_track": "Good flow. Keep going.",
    "speed_up": "Pick up the pace a little.",
    "slow_down": "Slow down. Let each point land.",
    "fewer_fillers": "Swap the fillers for a short pause.",
    "keep_talking": "Keep talking. Add an example.",
    "back_to_topic": "Bring it back to the topic.",
    "steady": "Breathe. Lower your pace and stay steady.",
}

SYSTEM_PROMPT = (
    "You coach a student live during a 1-minute Just-A-Minute speech. You see the last 5 seconds. "
    "Reply as JSON: {\"on_topic\": true|false, \"nudge\": \"<= 8 words, imperative, kind\"}. "
    "Base the nudge on the given state unless the speech is off topic."
)


def _wav_bytes(pcm: np.ndarray, sr: int = SR) -> bytes:
    pcm16 = (np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


def count_fillers(text: str) -> int:
    t = " " + re.sub(r"[^a-z' ]", " ", text.lower()) + " "
    n = sum(1 for w in t.split() if w in HESITATIONS)
    for p in FILLER_PHRASES:
        if p == "like":
            continue  # too ambiguous in a 5 s window
        n += t.count(f" {p} ")
    return n


def classify(words: int, dur_s: float, fillers: int, affect: Dict[str, Any]) -> str:
    """Rule-based state for one window. Order = priority."""
    if dur_s <= 0:
        return "keep_talking"
    wpm = words * 60.0 / dur_s
    if words <= 2:
        return "keep_talking"
    if float(affect.get("nervousness", 0)) >= 70 and wpm > 170:
        return "steady"
    if fillers >= 2:
        return "fewer_fillers"
    if wpm > 185:
        return "slow_down"
    if wpm < 95:
        return "speed_up"
    return "on_track"


@dataclass
class System1Coach:
    stt: Any  # SpeechToText: .transcribe(Path) -> Transcript
    llm: Optional[Any] = None  # JsonLLM: .complete_json(system, user) -> dict
    topic: str = ""
    window_s: float = 5.0
    use_llm: bool = True
    clock: Callable[[], float] = time.perf_counter
    _buf: List[np.ndarray] = field(default_factory=list)
    _n: int = 0
    _t: float = 0.0  # seconds of audio already scored
    _recent: List[str] = field(default_factory=list)

    def push(self, pcm16k: np.ndarray) -> None:
        a = np.asarray(pcm16k, dtype=np.float32)
        self._buf.append(a)
        self._n += a.size

    def due(self) -> bool:
        return self._n >= int(self.window_s * SR)

    def take(self) -> tuple[np.ndarray, float]:
        audio = np.concatenate(self._buf) if self._buf else np.zeros(0, np.float32)
        self._buf, self._n = [], 0
        start = self._t
        self._t += audio.size / SR
        return audio, start

    def _transcribe(self, audio: np.ndarray) -> str:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as f:
            f.write(_wav_bytes(audio))
            f.flush()
            return (self.stt.transcribe(Path(f.name)).text or "").strip()

    def step(self, audio: np.ndarray, start_s: float, affect: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        t0 = self.clock()
        affect = affect or {}
        dur = audio.size / SR
        rms = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
        text = ""
        if rms > 0.003:  # skip STT on silence
            try:
                text = self._transcribe(audio)
            except Exception as exc:
                logger.warning("system1 stt failed: %s", exc)
        words = len(text.split())
        fillers = count_fillers(text)
        state = classify(words, dur, fillers, affect)
        nudge = NUDGES[state]
        on_topic = True
        if self.use_llm and self.llm is not None and words >= 4:
            ctx = " ".join(self._recent[-2:])
            user = (f"Topic: {self.topic or 'unknown'}\nEarlier: {ctx}\nLast 5 s: {text}\n"
                    f"State: {state} (wpm {round(words * 60 / max(dur, 0.1))}, fillers {fillers})")
            try:
                out = self.llm.complete_json(SYSTEM_PROMPT, user)
                on_topic = bool(out.get("on_topic", True))
                if not on_topic and self.topic:
                    state = "back_to_topic"
                cand = str(out.get("nudge") or "").strip()
                if 0 < len(cand.split()) <= 10:
                    nudge = cand
                else:
                    nudge = NUDGES[state]
            except Exception as exc:
                logger.warning("system1 llm failed: %s", exc)
        if text:
            self._recent.append(text)
        return {
            "type": "system1",
            "start_sec": round(start_s, 2),
            "end_sec": round(start_s + dur, 2),
            "words": words,
            "wpm": round(words * 60 / dur) if dur > 0 else 0,
            "fillers": fillers,
            "state": state,
            "on_topic": on_topic,
            "nudge": nudge[:80],
            "latency_ms": round((self.clock() - t0) * 1000, 1),
        }
