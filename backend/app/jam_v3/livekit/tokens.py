"""Join tokens. The room is created by the first join using the RoomConfiguration embedded
in the token, which (a) dispatches the `jam-telemetry` agent and (b) starts an audio-only
room-composite egress to OGG. No server-side room API call is needed."""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Dict

from livekit import api

AGENT_NAME = "jam-telemetry"


def room_name_for(session_id: int) -> str:
    return f"jam-{int(session_id)}"


def create_join_token(
    *,
    api_key: str,
    api_secret: str,
    session_id: int,
    identity: str,
    name: str = "",
    ttl_s: int = 600,
    egress_dir: str = "/out",
    record: bool = True,
) -> Dict[str, Any]:
    room = room_name_for(session_id)
    cfg = api.RoomConfiguration(
        name=room,
        empty_timeout=60,
        departure_timeout=20,
        max_participants=2,  # candidate + telemetry agent
        agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME, metadata=json.dumps({"session_id": int(session_id)}))],
    )
    if record:
        cfg.egress.CopyFrom(
            api.RoomEgress(
                room=api.RoomCompositeEgressRequest(
                    room_name=room,
                    audio_only=True,
                    file_outputs=[
                        api.EncodedFileOutput(
                            file_type=api.EncodedFileType.OGG,
                            filepath=f"{egress_dir.rstrip('/')}/{room}/{{time}}.ogg",
                        )
                    ],
                )
            )
        )
    token = (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name(name or identity)
        .with_ttl(timedelta(seconds=ttl_s))
        .with_metadata(json.dumps({"session_id": int(session_id)}))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=False,  # only the agent publishes telemetry
            )
        )
        .with_room_config(cfg)
        .to_jwt()
    )
    return {"token": token, "room": room, "expires_in": ttl_s}


# --- Technical / HR / Guesstimate rounds: live STT over LiveKit --------------------------
INTERVIEW_AGENT_NAME = "interview-stt"
INTERVIEW_ROUNDS = ("technical", "hr", "guesstimate")


def interview_room_for(round_name: str, session_id: int) -> str:
    if round_name not in INTERVIEW_ROUNDS:
        raise ValueError(f"unknown round {round_name!r}")
    return f"iv-{round_name}-{int(session_id)}"


def create_interview_token(
    *,
    api_key: str,
    api_secret: str,
    round_name: str,
    session_id: int,
    identity: str,
    name: str = "",
    ttl_s: int = 3600,
) -> Dict[str, Any]:
    """Join token for an interview round. The room dispatches the `interview-stt` agent,
    which transcribes the candidate's mic and sends finals on data topic `transcript`.
    No egress: these rounds keep their own audio upload path."""
    room = interview_room_for(round_name, session_id)
    cfg = api.RoomConfiguration(
        name=room,
        empty_timeout=60,
        departure_timeout=20,
        max_participants=2,  # candidate + stt agent
        agents=[api.RoomAgentDispatch(
            agent_name=INTERVIEW_AGENT_NAME,
            metadata=json.dumps({"round": round_name, "session_id": int(session_id)}),
        )],
    )
    token = (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name(name or identity)
        .with_ttl(timedelta(seconds=ttl_s))
        .with_metadata(json.dumps({"round": round_name, "session_id": int(session_id)}))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=False,  # only the agent publishes transcripts
            )
        )
        .with_room_config(cfg)
        .to_jwt()
    )
    return {"token": token, "room": room, "expires_in": ttl_s}
