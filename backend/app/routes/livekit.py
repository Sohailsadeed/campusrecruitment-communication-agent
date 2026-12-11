"""LiveKit endpoints for JAM v3: join token and webhook receiver."""
from __future__ import annotations

import logging
from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.models.user import User
from app.routes.auth import get_current_user
from config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/livekit", tags=["LiveKit"])


class TokenRequest(BaseModel):
    session_id: int


class InterviewTokenRequest(BaseModel):
    round: Literal["technical", "hr", "guesstimate"]
    session_id: int


def _require_config() -> None:
    if not (settings.livekit_api_key and settings.livekit_api_secret and settings.livekit_public_url):
        raise HTTPException(503, "LiveKit is not configured (LIVEKIT_API_KEY/SECRET/PUBLIC_URL)")


@router.post("/token")
def issue_token(req: TokenRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    _require_config()
    from app.jam_v3.livekit.tokens import create_join_token

    out = create_join_token(
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
        session_id=req.session_id,
        identity=f"user-{user.id}",
        name=getattr(user, "full_name", "") or "",
        ttl_s=settings.livekit_token_ttl_s,
        egress_dir=settings.livekit_egress_dir,
        record=settings.livekit_record,
    )
    out["url"] = settings.livekit_public_url
    return out


@router.post("/interview-token")
def issue_interview_token(req: InterviewTokenRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    """Technical / HR / Guesstimate: mic goes to LiveKit, the interview-stt agent returns text."""
    _require_config()
    from app.jam_v3.livekit.tokens import create_interview_token

    out = create_interview_token(
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
        round_name=req.round,
        session_id=req.session_id,
        identity=f"user-{user.id}",
        name=getattr(user, "full_name", "") or "",
        ttl_s=max(settings.livekit_token_ttl_s, 3600),
    )
    out["url"] = settings.livekit_public_url
    return out


@router.post("/webhook")
async def webhook(request: Request) -> Dict[str, Any]:
    _require_config()
    from app.jam_v3.jobs import enqueue_process_session
    from app.jam_v3.livekit.webhook import handle_event, verify

    body = (await request.body()).decode()
    try:
        event = verify(body, request.headers.get("Authorization", ""), settings.livekit_api_key, settings.livekit_api_secret)
    except Exception as exc:  # bad signature or malformed body
        logger.warning("LiveKit webhook rejected: %s", exc)
        raise HTTPException(401, "invalid webhook signature")
    return handle_event(event, enqueue_process_session)
