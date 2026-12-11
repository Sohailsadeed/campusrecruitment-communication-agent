"""Post-session JAM v3 pipeline (P1 slice): audio -> STT words -> windows -> features -> scores -> narrative.

Every stage degrades instead of failing the whole run (constitution rule 5): a failed stage is
recorded under report["stages"][name] = "unavailable: <reason>".
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.jam_v3 import audio as A, relevance
from app.jam_v3 import narrative, scorer
from app.jam_v3.windows import session_metrics, window_metrics

logger = logging.getLogger(__name__)
PIPELINE_VERSION = "v3.p1"


def _affect(samples, sr: int, windows, analyze_prosody: Callable, analyze_emotion: Callable) -> List[Dict[str, Any]]:
    out = []
    for w in windows:
        chunk = samples[int(w.start_s * sr): int(w.end_s * sr)]
        row: Dict[str, Any] = {"idx": w.idx}
        row.update(analyze_prosody(chunk))
        if row.get("is_speaking", True):
            row.update(analyze_emotion(chunk))
        out.append(row)
    return out


def run(audio_path: Path, *, topic: str = "", settings=None, stt=None, llm=None,
        analyze_prosody: Optional[Callable] = None, analyze_emotion: Optional[Callable] = None,
        workdir: Optional[Path] = None,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """``on_progress`` gets each dimension as soon as it can be scored, so the report can fill in live:
    fluency/pace/pausing after STT, prosody/confidence after affect, content after the narrative."""
    if settings is None:
        from config import settings as _s
        settings = _s
    t0 = time.perf_counter()
    timings: Dict[str, float] = {}
    stages: Dict[str, str] = {}

    def emit(stage: str, dims: Dict[str, Any], keys, **extra: Any) -> None:
        if on_progress is None:
            return
        try:
            on_progress({"stage": stage, "dimensions": {k: dims[k] for k in keys}, **extra})
        except Exception:  # noqa: BLE001 - progress is best effort, never fail the run
            logger.debug("progress callback failed", exc_info=True)

    def lap(name: str) -> None:
        nonlocal t0
        timings[name] = round(time.perf_counter() - t0, 2)
        t0 = time.perf_counter()

    workdir = workdir or audio_path.parent
    raw = A.to_wav16k(audio_path, workdir / "raw.wav")
    samples, sr = A.read_pcm(raw)
    duration = len(samples) / sr
    snr = A.estimate_snr_db(samples, sr)
    clean, would_denoise = A.maybe_denoise(raw, snr)
    stages["denoise"] = "skipped (DNS64 licence pending)" if would_denoise else "not needed"
    lap("audio")

    if stt is None:
        from app.jam_v3.stt import get_stt
        stt = get_stt(settings)
    tr = stt.transcribe(clean)
    words = sorted(tr.words, key=lambda w: w.start)
    stages["stt"] = f"ok ({tr.provider}:{tr.model}{', cache' if tr.cache_hit else ''})"
    lap("stt")

    sess = session_metrics(words, duration)
    wins = window_metrics(words, duration)
    lap("windows")

    rel = None
    try:  # topic relevance by embedding similarity; None (unmeasured) when no topic was set
        rel = relevance.relevance(topic, tr.text, words)
        stages["relevance"] = "ok" if rel else "no topic"
    except Exception as exc:  # noqa: BLE001
        logger.exception("relevance stage failed")
        stages["relevance"] = f"unavailable: {exc}"
    lap("relevance")
    emit("speech", scorer.score(sess, wins, [], relevance=rel)["dimensions"], ("fluency", "pace", "pausing", "sustain"))

    try:
        if analyze_prosody is None:
            from app.services.prosody import analyze_prosody_chunk as analyze_prosody
        if analyze_emotion is None:
            from app.services.emotion import analyze_audio_chunk as analyze_emotion
        affect = _affect(samples, sr, wins, analyze_prosody, analyze_emotion)
        stages["affect"] = "ok"
    except Exception as exc:  # noqa: BLE001
        logger.exception("affect stage failed")
        affect, stages["affect"] = [], f"unavailable: {exc}"
    lap("affect")

    scores = scorer.score(sess, wins, affect, relevance=rel)
    emit("voice", scores["dimensions"], ("fluency", "pace", "pausing", "sustain", "prosody", "confidence"))
    try:
        legacy = scorer.legacy_score(sess)
    except Exception as exc:  # noqa: BLE001
        legacy, stages["legacy"] = None, f"unavailable: {exc}"

    narr = None
    try:
        if llm is None:
            from app.jam_v3.llm import get_llm
            llm = get_llm(settings)
        worst_ids = sorted({i for ids in scores["evidence"].values() for i in ids})
        worst = [{"window": w.idx, "t": f"{w.start_s:.1f}-{w.end_s:.1f}s", "text": w.text,
                  "wpm": w.wpm, "fillers": w.fillers, "longest_pause_s": w.longest_pause_s}
                 for w in wins if w.idx in worst_ids]
        narr = narrative.generate(llm, topic, tr.text, sess, scores, worst)
        if narr["content_score"]:
            scores = scorer.score(sess, wins, affect, content={"score": narr["content_score"]}, relevance=rel)
        for r in narr.get("rewrites", []):
            r["start_s"] = narrative.locate(r["quote"], words)
        stages["narrative"] = f"ok ({settings.llm_provider})"
    except Exception as exc:  # noqa: BLE001
        logger.exception("narrative stage failed")
        stages["narrative"] = f"unavailable: {exc}"
    lap("score+narrative")

    aff_by_idx = {a["idx"]: a for a in affect}
    return {
        "pipeline": PIPELINE_VERSION,
        "relevance": rel,
        "audio": {"duration_s": round(duration, 2), "snr_db": snr, "would_denoise": would_denoise},
        "transcript": {"text": tr.text, "provider": tr.provider, "model": tr.model,
                       "words": [w.__dict__ for w in words]},
        "session": sess,
        "windows": [dict(w.to_dict(), affect=aff_by_idx.get(w.idx)) for w in wins],
        "scores": scores,
        "legacy": legacy,
        "narrative": narr,
        "stages": stages,
        "timings_s": timings,
    }


def save(report: Dict[str, Any], path: Path) -> Path:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    return path
