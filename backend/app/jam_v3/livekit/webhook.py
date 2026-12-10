"""LiveKit webhook handling. Signature is verified with the API secret (JWT in the
Authorization header carries the body's sha256). On `egress_ended` with a finished file,
the post-session job is enqueued."""
from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, Optional

from livekit import api

logger = logging.getLogger(__name__)
_ROOM_RE = re.compile(r"^jam-(\d+)$")

Enqueue = Callable[[int, str, Dict[str, Any]], Any]


def verify(body: str, auth_header: str, api_key: str, api_secret: str) -> api.WebhookEvent:
    receiver = api.WebhookReceiver(api.TokenVerifier(api_key, api_secret))
    return receiver.receive(body, auth_header)


def session_id_from_room(room: str) -> Optional[int]:
    m = _ROOM_RE.match(room or "")
    return int(m.group(1)) if m else None


def handle_event(event: api.WebhookEvent, enqueue: Enqueue) -> Dict[str, Any]:
    if event.event != "egress_ended":
        return {"handled": False, "event": event.event}
    info = event.egress_info
    sid = session_id_from_room(info.room_name)
    status = api.EgressStatus.Name(info.status)
    if sid is None or status != "EGRESS_COMPLETE" or not info.file_results:
        logger.warning("egress_ended ignored: room=%s status=%s files=%d error=%s",
                       info.room_name, status, len(info.file_results), info.error)
        return {"handled": False, "event": event.event, "status": status}
    f = info.file_results[0]
    meta = {"egress_id": info.egress_id, "duration_ns": int(f.duration), "size": int(f.size)}
    enqueue(sid, f.location or f.filename, meta)
    return {"handled": True, "session_id": sid, "file": f.filename}
