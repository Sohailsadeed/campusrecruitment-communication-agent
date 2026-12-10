"""System-1 live coach (SPEC-006 live): one short nudge every hop (5 s) during a JAM.

Sliding window: every ``hop_s`` (default 5 s) the new audio is transcribed once, then the last
``window_s`` (default 10 s) of text is judged. Env: JAM_SYSTEM1_WINDOW_S, JAM_SYSTEM1_HOP_S.

Each hop: STT on the new audio -> rule-based state over the window (pace, fillers, silence, affect)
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
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import numpy as np

from app.jam_v3.windows import FILLER_PHRASES, HESITATIONS

logger = logging.getLogger(__name__)

TOPIC = "system1"
SR = 16000
WINDOW_S = 10.0
HOP_S = 5.0
# Rate thresholds, so the rules mean the same thing at any window length.
MIN_WORDS_PER_S = 0.4  # <= 2 words in 5 s, <= 4 in 10 s -> keep_talking
FILLERS_PER_MIN = 12.0  # 1+ in 5 s, 2+ in 10 s -> fewer_fillers (was 18: live recall 5/26 on SEP-28k replay)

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

def system_prompt(window_s: float = WINDOW_S) -> str:
    return (
        "You coach a student live during a 1-minute Just-A-Minute speech. "
        f"You see the last {window_s:g} seconds. "
        "Reply as JSON: {\"on_topic\": true|false, \"nudge\": \"<= 8 words, imperative, kind\"}. "
        "The nudge must say what the given state means (never the opposite) unless the speech is off topic. "
        "Audio only: never mention eye contact, posture, gestures or smiling."
    )


SYSTEM_PROMPT = system_prompt()


def _wav_bytes(pcm: np.ndarray, sr: int = SR) -> bytes:
    pcm16 = (np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


# "like" before which it is the verb ("I like", "would like"); otherwise a discourse filler (as windows.py).
_LIKE_VERB_PREV = {"i", "i'd", "would", "you", "we", "they", "to", "don't", "didn't", "we'd", "you'd", "really", "i'd"}


def count_fillers(text: str) -> int:
    t = " " + re.sub(r"[^a-z' ]", " ", text.lower()) + " "
    toks = t.split()
    n = sum(1 for w in toks if w in HESITATIONS)
    for p in FILLER_PHRASES:
        if p == "like":
            n += sum(1 for i, w in enumerate(toks) if w == "like" and (i == 0 or toks[i - 1] not in _LIKE_VERB_PREV))
            continue
        n += t.count(f" {p} ")
    return n


def count_repeats(text: str) -> int:
    """Adjacent whole-word repeats ("I I", "the the"): a stutter sign, not slow speech."""
    toks = re.sub(r"[^a-z' ]", " ", text.lower()).split()
    return sum(1 for a, b in zip(toks, toks[1:]) if a == b and a not in ("very", "no", "so"))


# Words a nudge must carry for its state, and words that contradict it. Off-script LLM lines fall back.
_NEEDS = {
    "fewer_fillers": ("filler", "um", "uh", "pause", "like"),
    "speed_up": ("pace", "faster", "pick up", "speed", "energy"),
    "slow_down": ("slow",),
    "keep_talking": ("keep talking", "keep going", "example", "continue", "go on", "more"),
    "steady": ("breathe", "steady", "calm"),
    "back_to_topic": ("topic", "back"),
}
_NEVER = ("eye contact", "posture", "gesture", "smile", "look at")
_CONTRA = {
    "speed_up": ("slow",),
    "slow_down": ("faster", "speed up", "pick up"),
    "on_track": ("slow", "faster", "speed", "filler", "wrap", "refocus", "revisit", "finish"),
    "steady": ("faster", "speed up"),
    "keep_talking": ("wrap", "finish", "slow"),
}


def nudge_fits(state: str, nudge: str) -> bool:
    n = nudge.lower()
    if any(w in n for w in _NEVER) or any(w in n for w in _CONTRA.get(state, ())):
        return False
    need = _NEEDS.get(state)
    return need is None or any(w in n for w in need)


def classify(words: int, dur_s: float, fillers: int, affect: Dict[str, Any]) -> str:
    """Rule-based state for one window of ``dur_s`` seconds. Order = priority."""
    if dur_s <= 0:
        return "keep_talking"
    wpm = words * 60.0 / dur_s
    if words <= MIN_WORDS_PER_S * dur_s:
        return "keep_talking"
    if float(affect.get("nervousness", 0)) >= 70 and wpm > 170:
        return "steady"
    if fillers * 60.0 / dur_s >= FILLERS_PER_MIN:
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
    window_s: float = WINDOW_S
    hop_s: float = HOP_S
    use_llm: bool = True
    clock: Callable[[], float] = time.perf_counter
    _buf: List[np.ndarray] = field(default_factory=list)
    _n: int = 0
    _t: float = 0.0  # seconds of audio already scored
    _recent: List[str] = field(default_factory=list)
    _hops: Deque[Tuple[float, float, str]] = field(default_factory=deque)  # (start, dur, text)

    def __post_init__(self) -> None:
        self.hop_s = max(1.0, float(self.hop_s))
        self.window_s = max(self.hop_s, float(self.window_s))

    def push(self, pcm16k: np.ndarray) -> None:
        a = np.asarray(pcm16k, dtype=np.float32)
        self._buf.append(a)
        self._n += a.size

    def due(self) -> bool:
        return self._n >= int(self.hop_s * SR)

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

    def _window(self, start_s: float, dur: float, text: str) -> Tuple[float, float, str, str]:
        """Add this hop, drop hops older than the window. Returns (start, dur, text, earlier)."""
        self._hops.append((start_s, dur, text))
        end = start_s + dur
        dropped: List[str] = []
        while self._hops and self._hops[0][0] < end - self.window_s - 1e-6:
            dropped.append(self._hops.popleft()[2])
        self._recent.extend(t for t in dropped if t)
        w_start = self._hops[0][0]
        w_text = " ".join(t for _, _, t in self._hops if t)
        return w_start, end - w_start, w_text, " ".join(self._recent[-2:])

    def step(self, audio: np.ndarray, start_s: float, affect: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Score one hop of new audio; the rules and the LLM see the whole window."""
        t0 = self.clock()
        affect = affect or {}
        hop_dur = audio.size / SR
        rms = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
        hop_text = ""
        if rms > 0.003:  # skip STT on silence
            try:
                hop_text = self._transcribe(audio)
            except Exception as exc:
                logger.warning("system1 stt failed: %s", exc)
        w_start, dur, text, ctx = self._window(start_s, hop_dur, hop_text)
        words = len(text.split())
        fillers = count_fillers(text)
        state = classify(words, dur, fillers, affect)
        repeats = count_repeats(text)
        if state == "speed_up" and repeats:
            state = "on_track"  # repeats slow the rate; telling a stutterer to speed up hurts
        nudge = NUDGES[state]
        on_topic = True
        if self.use_llm and self.llm is not None and words >= 4:
            user = (f"Topic: {self.topic or 'unknown'}\nEarlier: {ctx}\nLast {dur:g} s: {text}\n"
                    f"State: {state} (wpm {round(words * 60 / max(dur, 0.1))}, fillers {fillers})")
            try:
                out = self.llm.complete_json(system_prompt(self.window_s), user)
                on_topic = bool(out.get("on_topic", True))
                if not on_topic and self.topic:
                    state = "back_to_topic"
                cand = str(out.get("nudge") or "").strip()
                if 0 < len(cand.split()) <= 10 and nudge_fits(state, cand):
                    nudge = cand
                else:
                    nudge = NUDGES[state]
            except Exception as exc:
                logger.warning("system1 llm failed: %s", exc)
        return {
            "type": "system1",
            "start_sec": round(w_start, 2),
            "end_sec": round(w_start + dur, 2),
            "words": words,
            "wpm": round(words * 60 / dur) if dur > 0 else 0,
            "fillers": fillers,
            "repeats": repeats,
            "state": state,
            "on_topic": on_topic,
            "nudge": nudge[:80],
            "latency_ms": round((self.clock() - t0) * 1000, 1),
        }
