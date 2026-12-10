"""Pure-code scorer: six 0-100 dimensions with evidence window ids, plus the v2 legacy score."""
from __future__ import annotations

from statistics import mean, pstdev
from typing import Any, Dict, List, Optional, Sequence

from app.jam_v3.windows import WindowMetrics

DIMENSIONS = ("fluency", "pace", "pausing", "prosody", "confidence", "content")


def _clip(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(max(0.0, min(100.0, x)), 1)


def _worst(windows: Sequence[WindowMetrics], key, n: int = 3) -> List[int]:
    ranked = sorted(windows, key=key, reverse=True)
    return [w.idx for w in ranked[:n] if key(w) > 0]


def score(session: Dict[str, Any], windows: Sequence[WindowMetrics], affect: Sequence[Dict[str, Any]],
          content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    dur_min = max(session["duration_s"] / 60.0, 1e-6)
    fpm = session["filler_count"] / dur_min
    # Every stutter event (see windows.stutter_events) costs fluency, like a repeat did before.
    spm = session.get("stutter_count", session["repeats"]) / dur_min
    import math
    # Smooth decay: same as before for light disfluency, never pinned at 0 (heavy stutterers stay comparable).
    fluency = 100 * math.exp(-(6 * fpm + 8 * spm) / 100)

    wpm = session["wpm"]
    pace = 100 - (max(0, 120 - wpm) * 1.2 + max(0, wpm - 170) * 1.0)
    wpms = [w.wpm for w in windows if w.n_words]
    if len(wpms) > 2:
        pace -= min(15, pstdev(wpms) / 4)  # erratic pace

    pausing = 100 - 12 * session["freezes"] - 3 * session["hesitation_pauses"] - max(0, session["start_latency_s"] - 2) * 5

    # Unmeasured is None ("not measured"), never a made-up 50: a window only counts when the
    # affect model actually returned that value.
    spoken = [a for a in affect if a.get("is_speaking", True)]
    prosody = confidence = None
    stabs = [a["stability_score"] for a in spoken if a.get("stability_score") is not None]
    if stabs:
        pitches = [a["mean_pitch_hz"] for a in spoken if a.get("mean_pitch_hz")]
        pitch_sd = pstdev(pitches) if len(pitches) > 1 else 0
        monotone_pen = max(0, 15 - pitch_sd) * 1.5  # very flat pitch across windows
        prosody = mean(stabs) - monotone_pen + 10
    confs = [a["confidence_score"] for a in spoken if a.get("confidence_score") is not None]
    if confs:
        confidence = mean(confs)

    content_score = float((content or {}).get("score", 0)) or (50 + 50 * min(1.0, session["mattr"] / 0.75))

    dims = {
        "fluency": _clip(fluency), "pace": _clip(pace), "pausing": _clip(pausing),
        "prosody": _clip(prosody), "confidence": _clip(confidence), "content": _clip(content_score),
    }
    evidence = {
        "fluency": _worst(windows, lambda w: w.fillers + w.repeats),
        "pace": _worst(windows, lambda w: abs(w.wpm - 145) if w.n_words else 0),
        "pausing": _worst(windows, lambda w: w.longest_pause_s),
        "prosody": [a["idx"] for a in sorted((a for a in spoken if a.get("stability_score") is not None),
                                              key=lambda a: a["stability_score"])[:3]] if prosody is not None else [],
        "confidence": [a["idx"] for a in sorted((a for a in spoken if a.get("confidence_score") is not None),
                                                 key=lambda a: a["confidence_score"])[:3]] if confidence is not None else [],
        "content": [],
    }
    # Overall re-weights over the dimensions that were measured, so a missing one neither drags it down
    # nor props it up.
    weights = {"fluency": 0.2, "pace": 0.15, "pausing": 0.15, "prosody": 0.15, "confidence": 0.15, "content": 0.2}
    got = {k: w for k, w in weights.items() if dims[k] is not None}
    overall = _clip(sum(w * dims[k] for k, w in got.items()) / sum(got.values()))
    measured = {k: v for k, v in dims.items() if v is not None}
    return {"dimensions": dims, "overall": overall, "evidence": evidence,
            "weakest": min(measured, key=measured.get), "unmeasured": sorted(set(dims) - set(measured))}


def legacy_score(session: Dict[str, Any]) -> Dict[str, Any]:
    from app.services.analysis import evaluate_jam_rules

    s, verdict, infractions = evaluate_jam_rules(
        total_words=session["n_words"], total_fillers=session["filler_count"],
        repetitions_count=session["repeats"], duration_seconds=session["duration_s"],
        speaking_pace=session["wpm"], total_pause_time=session["pause_total_s"],
        longest_pause=session["longest_pause_s"],
    )
    return {"score": s, "verdict": verdict, "infractions": infractions}
