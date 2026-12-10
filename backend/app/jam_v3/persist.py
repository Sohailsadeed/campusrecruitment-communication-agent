"""Attach a v3 report to its DB session. The live room uses a temporary id (round_metadata.live_session_id);
the real session is created on upload, so whichever of (egress job, v2 analyze) finishes last links them."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)
REPORT_NAME = "v3_report.json"
PROGRESS_NAME = "v3_progress.json"


def report_path(live_id: int, host_dir: Path) -> Path:
    return Path(host_dir) / f"jam-{live_id}" / REPORT_NAME


def progress_path(live_id: int, host_dir: Path) -> Path:
    return Path(host_dir) / f"jam-{live_id}" / PROGRESS_NAME


def write_progress(path: Path, data: Dict[str, Any]) -> None:
    """Atomic write so a poll never reads half a file."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def read_progress(live_id: int, host_dir: Path) -> Optional[Dict[str, Any]]:
    p = progress_path(live_id, host_dir)
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def find_session_for_live_id(db, live_id: int, scan: int = 200):
    from app.models.session import Session as SessionModel

    for s in db.query(SessionModel).order_by(SessionModel.id.desc()).limit(scan):
        if (s.round_metadata or {}).get("live_session_id") == live_id:
            return s
    return None


def attach(db, session, report: Dict[str, Any]) -> None:
    from app.models.jam_v3 import JamScore, JamWindow

    sid = session.id
    db.query(JamWindow).filter(JamWindow.session_id == sid).delete()
    for w in report["windows"]:
        a = w.get("affect") or {}
        metrics = {k: v for k, v in w.items() if k not in ("affect", "idx", "start_s", "end_s")}
        metrics.update({k: a[k] for k in ("mean_pitch_hz", "pitch_std_hz", "hnr_db", "jitter_pct", "shimmer_pct",
                                         "stability_score", "confidence_score", "nervousness_score") if k in a})
        db.add(JamWindow(session_id=sid, idx=w["idx"], start_s=w["start_s"], end_s=w["end_s"], metrics=metrics,
                         arousal=a.get("arousal"), dominance=a.get("dominance"), valence=a.get("valence")))
    d = report["scores"]["dimensions"]
    row = db.get(JamScore, sid) or JamScore(session_id=sid)
    row.fluency, row.pace, row.pausing = d["fluency"], d["pace"], d["pausing"]
    row.prosody, row.confidence, row.content = d["prosody"], d["confidence"], d["content"]
    row.overall = report["scores"]["overall"]
    row.legacy_score = (report.get("legacy") or {}).get("score")
    row.evidence = report["scores"]["evidence"]
    row.narrative = report.get("narrative")
    row.stt_provider = report["transcript"]["provider"]
    row.llm_provider = (report.get("stages", {}).get("narrative") or "").split("(")[-1].rstrip(")") or None
    db.merge(row)

    rep = dict(session.report or {})
    rep["v3"] = {k: report[k] for k in ("pipeline", "scores", "narrative", "session", "stages", "timings_s", "legacy")}
    rep["v3"]["transcript_text"] = (report.get("transcript") or {}).get("text", "")
    session.report = rep
    meta = dict(session.round_metadata or {})
    meta["pipeline_version"] = report["pipeline"]
    session.round_metadata = meta
    db.commit()
    logger.info("JAM v3 report attached to session %s", sid)


def try_attach_for_session(db, session, host_dir: Path) -> bool:
    """Called after v2 analyze: link a v3 report that finished earlier."""
    live_id = (session.round_metadata or {}).get("live_session_id")
    if not live_id:
        return False
    p = report_path(int(live_id), host_dir)
    if not p.exists():
        return False
    attach(db, session, json.loads(p.read_text()))
    return True


def try_attach_for_live_id(db, live_id: int, report: Dict[str, Any]) -> Optional[int]:
    s = find_session_for_live_id(db, live_id)
    if s is None:
        return None
    attach(db, s, report)
    return s.id
