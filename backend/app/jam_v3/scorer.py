"""Pure-code scorer: six 0-100 dimensions with evidence window ids, plus the v2 legacy score."""
from __future__ import annotations

from statistics import mean, pstdev
from typing import Any, Dict, List, Optional, Sequence

from app.jam_v3.windows import WindowMetrics

DIMENSIONS = ("fluency", "pace", "pausing", "prosody", "confidence", "content")


def _clip(x: float) -> float:
    return round(max(0.0, min(100.0, x)), 1)


def _worst(windows: Sequence[WindowMetrics], key, n: int = 3) -> List[int]:
    ranked = sorted(windows, key=key, reverse=True)
    return [w.idx for w in ranked[:n] if key(w) > 0]


def score(session: Dict[str, Any], windows: Sequence[WindowMetrics], affect: Sequence[Dict[str, Any]],
          content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    dur_min = max(session["duration_s"] / 60.0, 1e-6)
    fpm = session["filler_count"] / dur_min
    # Every stutter event (see windows.stutter_events) costs fluency, like a repeat did before.
    spm = session.get("stutter_count", session["repeats"]) / dur_min
    fluency = 100 - 6 * fpm - 8 * spm

    wpm = session["wpm"]
    pace = 100 - (max(0, 120 - wpm) * 1.2 + max(0, wpm - 170) * 1.0)
    wpms = [w.wpm for w in windows if w.n_words]
    if len(wpms) > 2:
        pace -= min(15, pstdev(wpms) / 4)  # erratic pace

    pausing = 100 - 12 * session["freezes"] - 3 * session["hesitation_pauses"] - max(0, session["start_latency_s"] - 2) * 5

    spoken = [a for a in affect if a.get("is_speaking", True)]
    if spoken:
        stab = mean(a.get("stability_score", 80) for a in spoken)
        pitch_sd = pstdev([a.get("mean_pitch_hz", 0) for a in spoken]) if len(spoken) > 1 else 0
        monotone_pen = max(0, 15 - pitch_sd) * 1.5  # very flat pitch across windows
        prosody = stab - monotone_pen + 10
        confidence = mean(a.get("confidence_score", 50) for a in spoken)
    else:
        prosody, confidence = 50.0, 50.0

    content_score = float((content or {}).get("score", 0)) or (50 + 50 * min(1.0, session["mattr"] / 0.75))

    dims = {
        "fluency": _clip(fluency), "pace": _clip(pace), "pausing": _clip(pausing),
        "prosody": _clip(prosody), "confidence": _clip(confidence), "content": _clip(content_score),
    }
    evidence = {
        "fluency": _worst(windows, lambda w: w.fillers + w.repeats),
        "pace": _worst(windows, lambda w: abs(w.wpm - 145) if w.n_words else 0),
        "pausing": _worst(windows, lambda w: w.longest_pause_s),
        "prosody": [a["idx"] for a in sorted(spoken, key=lambda a: a.get("stability_score", 100))[:3]] if spoken else [],
        "confidence": [a["idx"] for a in sorted(spoken, key=lambda a: a.get("confidence_score", 100))[:3]] if spoken else [],
        "content": [],
    }
    overall = _clip(0.2 * dims["fluency"] + 0.15 * dims["pace"] + 0.15 * dims["pausing"]
                    + 0.15 * dims["prosody"] + 0.15 * dims["confidence"] + 0.2 * dims["content"])
    return {"dimensions": dims, "overall": overall, "evidence": evidence,
            "weakest": min(dims, key=dims.get)}


def legacy_score(session: Dict[str, Any]) -> Dict[str, Any]:
    from app.services.analysis import evaluate_jam_rules

    s, verdict, infractions = evaluate_jam_rules(
        total_words=session["n_words"], total_fillers=session["filler_count"],
        repetitions_count=session["repeats"], duration_seconds=session["duration_s"],
        speaking_pace=session["wpm"], total_pause_time=session["pause_total_s"],
        longest_pause=session["longest_pause_s"],
    )
    return {"score": s, "verdict": verdict, "infractions": infractions}
