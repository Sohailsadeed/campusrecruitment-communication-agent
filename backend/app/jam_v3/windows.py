"""Windowing and code-only speech metrics over word timestamps (no models)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Sequence

from app.jam_v3.contracts import Word

HESITATIONS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "hmm", "mm", "eh"}
FILLER_PHRASES = ["you know", "i mean", "kind of", "sort of", "you see", "basically", "actually", "like"]
# "like"/"actually"/"basically" count only when they sit between pauses or start a clause; kept simple here.
MICRO_PAUSE, HESITATION_PAUSE, FREEZE_PAUSE = 0.3, 0.8, 1.5
# Utterance-fluency silent-pause threshold (de Jong & Bosker 2013: 250 ms).
SILENT_PAUSE = 0.25


def count_syllables(text: str) -> int:
    """Heuristic English syllable count (vowel groups), about +/-10% against a dictionary."""
    t = re.sub(r"[^a-z]", "", text.lower())
    if not t:
        return 0
    if len(t) <= 3:
        return 1
    t = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", t)
    t = re.sub(r"^y", "", t)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", t)))


def norm(t: str) -> str:
    return re.sub(r"[^a-z']", "", t.lower())


@dataclass
class Pause:
    start: float
    end: float

    @property
    def dur(self) -> float:
        return round(self.end - self.start, 3)


def pauses_between(words: Sequence[Word], min_gap: float = MICRO_PAUSE) -> List[Pause]:
    return [Pause(a.end, b.start) for a, b in zip(words, words[1:]) if b.start - a.end >= min_gap]


# "like" is a filler (discourse marker / quotative) unless it is the verb: "I like", "would like".
_LIKE_VERB_BEFORE = {"i", "you", "we", "they", "would", "to", "dont", "didnt", "doesnt", "really", "also",
                     "might", "may", "id", "youd", "wed", "theyd", "just", "feel", "feels", "felt", "look", "looks", "looked",
                     "seem", "seems", "sound", "sounds"}


def _like_is_filler(words: Sequence[Word], i: int) -> bool:
    if i == 0:
        return True
    prev_raw = words[i - 1].text.rstrip()
    if prev_raw[-1:] in ",.?!;:":
        return True
    return norm(prev_raw).replace("'", "") not in _LIKE_VERB_BEFORE


def count_fillers(words: Sequence[Word]) -> Dict[str, int]:
    toks = [norm(w.text) for w in words]
    out: Dict[str, int] = {}
    for i, t in enumerate(toks):
        if t in HESITATIONS:
            out[t] = out.get(t, 0) + 1
        elif t == "like" and _like_is_filler(words, i):
            out["like"] = out.get("like", 0) + 1
    text = " " + " ".join(toks) + " "
    for p in ("you know", "i mean", "kind of", "sort of", "you see"):
        c = text.count(" " + p + " ")
        if c:
            out[p] = c
    return out


def count_repeats(words: Sequence[Word]) -> int:
    """Immediate repeats ("the the", "I I") - a stutter/disfluency cue."""
    toks = [norm(w.text) for w in words]
    return sum(1 for a, b in zip(toks, toks[1:]) if a and a == b)


def stutter_events(words: Sequence[Word]) -> List[Dict]:
    """Timed stutter events for the report. Owner decision 2026-12-11: stutter events are shown AND
    lower the fluency score. Only word repetitions are detected today (SEP-28k WordRep F1 .81);
    blocks, prolongations and sound repetitions join this list once a detector reaches held-out
    F1 >= .5 (evals/stutter_head.py is at .35-.40), so users are not penalised for false alarms."""
    out = []
    for a, b in zip(words, words[1:]):
        t = norm(a.text)
        if t and t == norm(b.text):
            _w = re.sub(r"[^a-z']", "", str(getattr(a, "text", None) or getattr(a, "word", "")).lower())
            if _w in HESITATIONS:
                continue  # 'um um' is already counted as fillers
            out.append({"type": "word_repetition", "start_s": round(a.start, 2), "end_s": round(b.end, 2),
                        "text": f"{a.text} {b.text}"})
    return out


def mattr(words: Sequence[Word], w: int = 25) -> float:
    toks = [norm(x.text) for x in words if norm(x.text)]
    if not toks:
        return 0.0
    if len(toks) <= w:
        return round(len(set(toks)) / len(toks), 3)
    vals = [len(set(toks[i:i + w])) / w for i in range(len(toks) - w + 1)]
    return round(sum(vals) / len(vals), 3)


@dataclass
class WindowMetrics:
    idx: int
    start_s: float
    end_s: float
    n_words: int
    wpm: float
    fillers: int
    repeats: int
    micro_pauses: int
    hesitation_pauses: int
    freezes: int
    longest_pause_s: float
    text: str
    extra: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return asdict(self)


def make_windows(duration_s: float, win: float = 5.0, hop: float = 2.5) -> List[tuple]:
    if duration_s <= 0:
        return []
    out, s = [], 0.0
    while s < duration_s:
        out.append((round(s, 3), round(min(s + win, duration_s), 3)))
        if s + win >= duration_s:
            break
        s += hop
    return out


def window_metrics(words: Sequence[Word], duration_s: float, win: float = 5.0, hop: float = 2.5) -> List[WindowMetrics]:
    out = []
    for i, (a, b) in enumerate(make_windows(duration_s, win, hop)):
        ws = [w for w in words if w.start < b and w.end > a]
        ps = [p for p in pauses_between(ws) if p.start >= a and p.end <= b]
        span = max(b - a, 1e-6)
        out.append(WindowMetrics(
            idx=i, start_s=a, end_s=b, n_words=len(ws), wpm=round(len(ws) / span * 60, 1),
            fillers=sum(count_fillers(ws).values()), repeats=count_repeats(ws),
            micro_pauses=sum(1 for p in ps if MICRO_PAUSE <= p.dur < HESITATION_PAUSE),
            hesitation_pauses=sum(1 for p in ps if HESITATION_PAUSE <= p.dur < FREEZE_PAUSE),
            freezes=sum(1 for p in ps if p.dur >= FREEZE_PAUSE),
            longest_pause_s=max((p.dur for p in ps), default=0.0),
            text=" ".join(w.text for w in ws),
        ))
    return out


def session_metrics(words: Sequence[Word], duration_s: float) -> Dict:
    ps = pauses_between(words)
    speech_s = (words[-1].end - words[0].start) if words else 0.0
    lead = words[0].start if words else duration_s
    fillers = count_fillers(words)
    events = stutter_events(words)
    # Standards-based measures (SSI-4 %SS; Skehan/de Jong speed and breakdown).
    n_syll = sum(count_syllables(w.text) for w in words)
    phonation_s = sum(max(0.0, w.end - w.start) for w in words)
    silent = [p.dur for p in pauses_between(words, SILENT_PAUSE)]
    dmin = max(duration_s / 60.0, 1e-6)
    hes = sum(1 for w in words if norm(w.text) in HESITATIONS)
    top3 = sorted((e["end_s"] - e["start_s"] for e in events), reverse=True)[:3]
    return {
        "duration_s": round(duration_s, 2),
        "n_words": len(words),
        "wpm": round(len(words) / speech_s * 60, 1) if speech_s > 0 else 0.0,
        "articulation_wpm": round(len(words) / max(speech_s - sum(p.dur for p in ps), 1e-6) * 60, 1) if words else 0.0,
        "fillers": fillers,
        "filler_count": sum(fillers.values()),
        "repeats": count_repeats(words),
        "stutter_events": events,
        "stutter_count": len(events),
        "pause_total_s": round(sum(p.dur for p in ps if p.dur >= HESITATION_PAUSE), 2),
        "longest_pause_s": round(max((p.dur for p in ps), default=0.0), 2),
        "freezes": sum(1 for p in ps if p.dur >= FREEZE_PAUSE),
        "hesitation_pauses": sum(1 for p in ps if HESITATION_PAUSE <= p.dur < FREEZE_PAUSE),
        "start_latency_s": round(lead, 2),
        "mattr": mattr(words),
        "n_syllables": n_syll,
        "speech_rate_sps": round(n_syll / duration_s, 2) if duration_s > 0 else 0.0,
        "articulation_rate_sps": round(n_syll / phonation_s, 2) if phonation_s > 0 else 0.0,
        "phonation_time_ratio": round(min(1.0, phonation_s / duration_s), 3) if duration_s > 0 else 0.0,
        "silent_pauses_per_min": round(len(silent) / dmin, 1),
        "mean_silent_pause_s": round(sum(silent) / len(silent), 2) if silent else 0.0,
        "filled_pauses_per_min": round(hes / dmin, 1),
        "mean_length_of_run_syl": round(n_syll / (len(silent) + 1), 1) if words else 0.0,
        "pct_syllables_stuttered": round(100 * len(events) / n_syll, 1) if n_syll else 0.0,
        "stutter_top3_mean_s": round(sum(top3) / len(top3), 2) if top3 else 0.0,
    }
