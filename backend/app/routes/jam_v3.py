"""JAM v3 read endpoints: six-dimension scores, narrative and the per-window timeline."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database.engine import get_db
from app.models.jam_v3 import JamScore, JamWindow
from app.models.session import Session as SessionModel

router = APIRouter(prefix="/api/sessions", tags=["JAM v3"])


@router.get("/{session_id}/v3")
def get_v3(session_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    s = db.get(SessionModel, session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    sc = db.get(JamScore, session_id)
    if sc is None:
        raise HTTPException(404, "No JAM v3 result for this session yet")
    v3 = (s.report or {}).get("v3", {})
    return {
        "session_id": session_id,
        "pipeline": v3.get("pipeline"),
        "dimensions": {k: getattr(sc, k) for k in ("fluency", "pace", "pausing", "prosody", "confidence", "content")},
        "overall": sc.overall,
        "legacy_score": sc.legacy_score,
        "evidence": sc.evidence,
        "narrative": sc.narrative,
        "transcript": v3.get("transcript_text"),
        "metrics": v3.get("session"),
        "stages": v3.get("stages"),
        "providers": {"stt": sc.stt_provider, "llm": sc.llm_provider},
    }


@router.get("/{session_id}/v3/progress")
def get_v3_progress(session_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Dimensions scored so far while the v3 job runs, so the report can show each one as it lands."""
    from app.jam_v3 import persist
    from config import settings

    s = db.get(SessionModel, session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    live_id = (s.round_metadata or {}).get("live_session_id")
    prog = persist.read_progress(int(live_id), settings.livekit_egress_host_dir) if live_id else None
    if prog is None:
        raise HTTPException(404, "JAM v3 has not started for this session yet")
    return {"session_id": session_id, **prog}


@router.get("/{session_id}/windows")
def get_windows(session_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    rows = db.query(JamWindow).filter(JamWindow.session_id == session_id).order_by(JamWindow.idx).all()
    return {"session_id": session_id, "windows": [
        {"idx": w.idx, "start_s": w.start_s, "end_s": w.end_s, "metrics": w.metrics,
         "arousal": w.arousal, "dominance": w.dominance, "valence": w.valence, "state": w.state}
        for w in rows]}
