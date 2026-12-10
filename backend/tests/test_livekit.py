import base64
import hashlib
import json

from google.protobuf import json_format
from livekit import api

from app.jam_v3.livekit.tokens import AGENT_NAME, create_join_token, room_name_for
from app.jam_v3.livekit.webhook import handle_event, session_id_from_room, verify

KEY, SECRET = "devkey", "devsecret-devsecret-devsecret-32"


def _claims(jwt: str) -> dict:
    body = jwt.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def test_join_token_grants_dispatch_and_egress():
    out = create_join_token(api_key=KEY, api_secret=SECRET, session_id=42, identity="user-7", ttl_s=600)
    assert out["room"] == "jam-42" == room_name_for(42)
    c = _claims(out["token"])
    assert c["iss"] == KEY and c["sub"] == "user-7"
    assert c["exp"] - c["nbf"] == 600
    v = c["video"]
    assert v["roomJoin"] and v["room"] == "jam-42" and v["canPublish"]
    assert not v.get("canPublishData", False)
    rc = c["roomConfig"]
    assert rc["agents"][0]["agentName"] == AGENT_NAME
    assert json.loads(rc["agents"][0]["metadata"]) == {"session_id": 42}
    eg = rc["egress"]["room"]
    assert eg["audioOnly"] and eg["fileOutputs"][0]["filepath"] == "/out/jam-42/{time}.ogg"
    # and the token verifies with the same secret
    api.TokenVerifier(KEY, SECRET).verify(out["token"])


def _signed(event: api.WebhookEvent) -> tuple[str, str]:
    body = json_format.MessageToJson(event)
    sha = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    tok = api.AccessToken(KEY, SECRET).with_sha256(sha).to_jwt()
    return body, tok


def _egress_event(room="jam-42", status=api.EgressStatus.EGRESS_COMPLETE) -> api.WebhookEvent:
    info = api.EgressInfo(egress_id="EG_1", room_name=room, status=status)
    info.file_results.add(filename="/out/jam-42/1.ogg", location="/out/jam-42/1.ogg", duration=61_000_000_000, size=900_000)
    return api.WebhookEvent(event="egress_ended", egress_info=info)


def test_webhook_verified_and_enqueues():
    body, tok = _signed(_egress_event())
    ev = verify(body, tok, KEY, SECRET)
    calls = []
    out = handle_event(ev, lambda sid, loc, meta: calls.append((sid, loc, meta)))
    assert out["handled"] and calls[0][0] == 42 and calls[0][1].endswith(".ogg")
    assert calls[0][2]["egress_id"] == "EG_1"


def test_webhook_bad_signature_rejected():
    body, _ = _signed(_egress_event())
    bad = api.AccessToken(KEY, "x" * 32).with_sha256("nope").to_jwt()
    try:
        verify(body, bad, KEY, SECRET)
    except Exception:
        return
    raise AssertionError("expected rejection")


def test_failed_egress_and_other_events_ignored():
    calls = []
    ev = _egress_event(status=api.EgressStatus.EGRESS_FAILED)
    assert not handle_event(ev, lambda *a: calls.append(a))["handled"]
    assert not handle_event(api.WebhookEvent(event="room_started"), lambda *a: calls.append(a))["handled"]
    assert not handle_event(_egress_event(room="other-1"), lambda *a: calls.append(a))["handled"]
    assert calls == []
    assert session_id_from_room("jam-9") == 9 and session_id_from_room("jam-x") is None


def test_egress_path_maps_to_backend_mount():
    from app.jam_v3.jobs import to_host_path

    assert to_host_path("/out/jam-42/1.ogg", "/out", "/srv/uploads/livekit") == "/srv/uploads/livekit/jam-42/1.ogg"
    assert to_host_path("s3://b/k.ogg", "/out", "/x") == "s3://b/k.ogg"
