"""Pure-code scorer: six 0-100 dimensions with evidence window ids, plus the v2 legacy score."""
from __future__ import annotations

from statistics import mean, pstdev
from typing import Any, Dict, List, Optional, Sequence

from app.jam_v3.windows import WindowMetrics

DIMENSIONS = ("fluency", "pace", "pausing", "sustain", "prosody", "confidence", "content", "relevance")


def _clip(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(max(0.0, min(100.0, x)), 1)


def _worst(windows: Sequence[WindowMetrics], key, n: int = 3) -> List[int]:
    ranked = sorted(windows, key=key, reverse=True)
    return [w.idx for w in ranked[:n] if key(w) > 0]


# SSI-4 (Riley 2009) speaking-task tables, readers. (upper %SS bound, task score)
SSI4_FREQ = ((1.5, 4), (2.5, 6), (3.5, 8), (5.5, 10), (7.5, 12), (11.5, 14), (21.5, 16))
# (upper mean-of-3-longest duration in s, score)
SSI4_DUR = ((0.5, 2), (0.9, 4), (1.9, 6), (2.9, 8), (4.9, 10), (9.9, 12), (29.9, 14), (59.9, 16))
SSI4_MAX = 36  # frequency 18 + duration 18; physical concomitants need video and are not scored


def ssi4_frequency(pct_ss: float) -> int:
    if pct_ss < 0.5:
        return 0
    return next((s for lim, s in SSI4_FREQ if pct_ss < lim), 18)


def ssi4_duration(mean_s: float) -> int:
    if mean_s <= 0:
        return 0
    return next((s for lim, s in SSI4_DUR if mean_s <= lim), 18)


def score(session: Dict[str, Any], windows: Sequence[WindowMetrics], affect: Sequence[Dict[str, Any]],
          content: Optional[Dict[str, Any]] = None, relevance: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    # Fluency: SSI-4 frequency (%SS) + duration (mean of the 3 longest events), scaled to 0-100.
    # Fillers are reported (filled_pauses_per_min) but are not stuttering, so they no longer cost fluency.
    ssi_f = ssi4_frequency(session.get("pct_syllables_stuttered", 0.0))
    ssi_d = ssi4_duration(session.get("stutter_top3_mean_s", 0.0))
    fluency = 100 * (1 - (ssi_f + ssi_d) / SSI4_MAX)

    wpm = session["wpm"]
    pace = 100 - (max(0, 120 - wpm) * 1.2 + max(0, wpm - 170) * 1.0)
    wpms = [w.wpm for w in windows if w.n_words]
    if len(wpms) > 2:
        pace -= min(15, pstdev(wpms) / 4)  # erratic pace

    # Sustained speech: how much the speaker keeps producing (150 wpm over the turn = 100). Unlike pace,
    # talking fast is never penalised here; it tracked the examiner mark better (r .46 vs .37).
    sustain = min(100.0, 100 * wpm / 150)

    # Pausing: phonation-time ratio = speech rate / articulation rate = share of the turn spent speaking.
    pausing = 100 * session.get("phonation_time_ratio", 0.0)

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
        "fluency": _clip(fluency), "pace": _clip(pace), "pausing": _clip(pausing), "sustain": _clip(sustain),
        "prosody": _clip(prosody), "confidence": _clip(confidence), "content": _clip(content_score),
        # Topic relevance: embedding similarity (relevance.py), None when no topic was set.
        "relevance": _clip((relevance or {}).get("score")),
    }
    evidence = {
        "fluency": _worst(windows, lambda w: w.fillers + w.repeats),
        "pace": _worst(windows, lambda w: abs(w.wpm - 145) if w.n_words else 0),
        "pausing": _worst(windows, lambda w: w.longest_pause_s),
        "sustain": _worst(windows, lambda w: -w.wpm),
        "prosody": [a["idx"] for a in sorted((a for a in spoken if a.get("stability_score") is not None),
                                              key=lambda a: a["stability_score"])[:3]] if prosody is not None else [],
        "confidence": [a["idx"] for a in sorted((a for a in spoken if a.get("confidence_score") is not None),
                                                 key=lambda a: a["confidence_score"])[:3]] if confidence is not None else [],
        "content": [],
        "relevance": [],
    }
    # Overall re-weights over the dimensions that were measured, so a missing one neither drags it down
    # nor props it up.
    # Fitted on S&I 2025 dev P3 (n=171, examiner holistic mark): overall r .36 -> ~.48.
    weights = {"fluency": 0.05, "pace": 0.15, "pausing": 0.3, "sustain": 0.2, "prosody": 0.05, "confidence": 0.15,
               "content": 0.05, "relevance": 0.05}
    got = {k: w for k, w in weights.items() if dims[k] is not None}
    overall = _clip(sum(w * dims[k] for k, w in got.items()) / sum(got.values()))
    measured = {k: v for k, v in dims.items() if v is not None}
    standards = {"ssi4_frequency": ssi_f, "ssi4_duration": ssi_d, "ssi4_partial": ssi_f + ssi_d}
    return {"dimensions": dims, "overall": overall, "standards": standards, "evidence": evidence,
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
