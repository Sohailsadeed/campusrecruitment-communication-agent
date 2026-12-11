import base64
import json

import pytest
from livekit import api

from app.jam_v3.livekit.tokens import INTERVIEW_AGENT_NAME, create_interview_token, interview_room_for

KEY, SECRET = "devkey", "devsecret-devsecret-devsecret-32"


def _claims(jwt: str) -> dict:
    body = jwt.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


@pytest.mark.parametrize("rnd", ["technical", "hr", "guesstimate"])
def test_interview_token_dispatches_stt_agent_without_egress(rnd):
    out = create_interview_token(api_key=KEY, api_secret=SECRET, round_name=rnd, session_id=9,
                                 identity="user-3", ttl_s=3600)
    assert out["room"] == f"iv-{rnd}-9" == interview_room_for(rnd, 9)
    c = _claims(out["token"])
    v = c["video"]
    assert v["roomJoin"] and v["room"] == out["room"] and v["canPublish"]
    assert not v.get("canPublishData", False)
    rc = c["roomConfig"]
    assert rc["agents"][0]["agentName"] == INTERVIEW_AGENT_NAME
    assert json.loads(rc["agents"][0]["metadata"]) == {"round": rnd, "session_id": 9}
    assert "egress" not in rc
    api.TokenVerifier(KEY, SECRET).verify(out["token"])


def test_unknown_round_rejected():
    with pytest.raises(ValueError):
        interview_room_for("jam", 1)
