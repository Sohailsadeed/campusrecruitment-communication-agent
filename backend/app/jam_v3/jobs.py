"""RQ jobs for JAM v3. `process_session` is the post-session entry point; P1 fills in the
full pipeline (denoise -> STT -> windows -> features -> scores -> narrative)."""
from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


def process_session(session_id: int, audio_location: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    logger.info("JAM v3 session %s recording ready at %s (%s)", session_id, audio_location, meta)
    return {"session_id": session_id, "audio": audio_location, "status": "queued_for_pipeline"}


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
