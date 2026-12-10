"""RQ jobs for JAM v3. `process_session` is the post-session entry point: it runs
`pipeline.run` (audio -> STT -> windows -> features -> scores -> narrative) and links the result."""
from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


def process_session(session_id: int, audio_location: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    """Run the v3 pipeline on an egress recording. `session_id` is the live room id; the DB session
    (created later on upload) is linked through round_metadata.live_session_id."""
    from pathlib import Path

    from app.database.engine import SessionLocal
    from app.jam_v3 import persist, pipeline
    from config import settings

    logger.info("JAM v3 live session %s recording ready at %s (%s)", session_id, audio_location, meta)
    audio = Path(audio_location)
    out_dir = persist.report_path(session_id, settings.livekit_egress_host_dir).parent
    out_dir.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        s = persist.find_session_for_live_id(db, session_id)
        topic = (((s.round_metadata or {}).get("topic") or s.title) if s else "") or ""
        prog = persist.progress_path(session_id, settings.livekit_egress_host_dir)
        state: Dict[str, Any] = {"stage": "started", "dimensions": {}, "done": False}

        def on_progress(p: Dict[str, Any]) -> None:
            state.update(p)
            persist.write_progress(prog, state)

        persist.write_progress(prog, state)
        try:
            report = pipeline.run(audio, topic=topic, settings=settings, workdir=out_dir, on_progress=on_progress)
        except Exception:
            persist.write_progress(prog, {**state, "stage": "failed", "done": True})
            raise
        report["live_session_id"] = session_id
        pipeline.save(report, persist.report_path(session_id, settings.livekit_egress_host_dir))
        linked = persist.try_attach_for_live_id(db, session_id, report)
        persist.write_progress(prog, {"stage": "done", "dimensions": report["scores"]["dimensions"],
                                      "overall": report["scores"]["overall"], "done": True})
    finally:
        db.close()
    logger.info("JAM v3 live session %s done: overall=%s linked_session=%s stages=%s",
                session_id, report["scores"]["overall"], linked, report["stages"])
    return {"live_session_id": session_id, "session_id": linked, "overall": report["scores"]["overall"],
            "stages": report["stages"], "timings_s": report["timings_s"]}


def to_host_path(location: str, egress_dir: str, host_dir: str) -> str:
    """Egress writes inside its container (/out/...); the backend sees the bind mount."""
    egress_dir = egress_dir.rstrip("/")
    if location.startswith(egress_dir + "/"):
        return str(host_dir).rstrip("/") + location[len(egress_dir):]
    return location


def enqueue_process_session(session_id: int, audio_location: str, meta: Dict[str, Any]) -> Any:
    from redis import Redis
    from rq import Queue

    from config import settings

    audio_location = to_host_path(audio_location, settings.livekit_egress_dir, str(settings.livekit_egress_host_dir))

    q = Queue("jam_v3", connection=Redis.from_url(settings.redis_url))
    return q.enqueue(process_session, session_id, audio_location, meta, job_timeout=900)
