"""Realtime System-1 replay: a fake speaker streams SEP-28k episode stretches into LiveKit at
live pace; the real jamv3_agent coaches; we log every system1/telemetry message with arrival time.
Run inside jamv3_agent:  python /tmp/rt_replay.py [n_stretches]
"""
import asyncio, csv, json, os, subprocess, sys, time, uuid
import numpy as np
from livekit import rtc, api

SR = 16000
STRETCH_S = 60.0
ROOT = "/app/.eval_data/sep28k"
OUT = f"{ROOT}/report/rt_replay.json"
SHOWS = ("HeStutters", "HVSA")  # held-out shows
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
URL = os.environ.get("LIVEKIT_URL", "http://livekit:7880").replace("http", "ws", 1)


def load_labels():
    rows = []
    with open(f"{ROOT}/SEP-28k_labels.csv") as f:
        for r in csv.DictReader(f, skipinitialspace=True):
            rows.append({k.strip(): v.strip() for k, v in r.items()})
    return rows


def pick_stretches(labels):
    avail = {fn[:-4] for fn in os.listdir(f"{ROOT}/episodes")}
    by_ep = {}
    for r in labels:
        key = f"{r['Show']}_{r['EpId']}"
        if r["Show"] in SHOWS and key in avail and r["PoorAudioQuality"] == "0" and r["Music"] == "0":
            by_ep.setdefault(key, []).append(r)
    cands = []
    for key, rs in by_ep.items():
        starts = sorted(int(r["Start"]) / SR for r in rs)
        for s in starts:
            inside = [r for r in rs if s <= int(r["Start"]) / SR and int(r["Stop"]) / SR <= s + STRETCH_S]
            cands.append((len(inside), key, s, inside))
    cands.sort(key=lambda c: -c[0])
    picked, used = [], set()
    for n, key, s, inside in cands:
        if key in used:
            continue
        used.add(key)
        picked.append((key, s, inside))
        if len(picked) >= N:
            break
    return picked


def decode(key, start, dur):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", f"{ROOT}/episodes/{key}.mp3",
           "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.int16)


async def run_one(idx, key, start, inside):
    pcm = decode(key, start, STRETCH_S)
    room_name = f"jam-rt{idx}{uuid.uuid4().hex[:4]}-0"
    tok = (api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
           .with_identity(f"rt-speaker-{idx}").with_grants(api.VideoGrants(room_join=True, room=room_name)).to_jwt())
    lk = api.LiveKitAPI(os.environ.get("LIVEKIT_URL", "http://livekit:7880"),
                        os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
    await lk.room.create_room(api.CreateRoomRequest(name=room_name, empty_timeout=30))
    await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
        agent_name="jam-telemetry", room=room_name, metadata=json.dumps({"session_id": 0})))
    room = rtc.Room()
    msgs = []
    t0 = None

    @room.on("data_received")
    def _d(pkt: rtc.DataPacket):
        try:
            body = json.loads(pkt.data.decode())
        except Exception:
            body = {"raw": len(pkt.data)}
        msgs.append({"topic": pkt.topic, "t_recv": round(time.monotonic() - t0, 3) if t0 else None, "body": body})

    await room.connect(URL, tok)
    # wait up to 20 s for the agent to join
    for _ in range(200):
        if room.remote_participants:
            break
        await asyncio.sleep(0.1)
    agent_joined = bool(room.remote_participants)
    src = rtc.AudioSource(SR, 1)
    track = rtc.LocalAudioTrack.create_audio_track("mic", src)
    await room.local_participant.publish_track(track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
    await asyncio.sleep(1.0)
    step = SR // 100  # 10 ms frames
    t0 = time.monotonic()
    for i in range(0, pcm.size - step + 1, step):
        fr = rtc.AudioFrame.create(SR, 1, step)
        np.copyto(np.frombuffer(fr.data, dtype=np.int16), pcm[i:i + step])
        await src.capture_frame(fr)
        target = t0 + (i + step) / SR
        d = target - time.monotonic()
        if d > 0:
            await asyncio.sleep(d)
    await asyncio.sleep(10.0)  # let the last hop land
    await room.disconnect()
    try:
        await lk.room.delete_room(api.DeleteRoomRequest(room=room_name))
    except Exception:
        pass
    await lk.aclose()
    clips = [{"t0": round(int(r["Start"]) / SR - start, 2), "t1": round(int(r["Stop"]) / SR - start, 2),
              **{k: int(r[k]) for k in ("Prolongation", "Block", "SoundRep", "WordRep", "Interjection",
                                         "NaturalPause", "NoSpeech", "NoStutteredWords")}} for r in inside]
    return {"room": room_name, "episode": key, "ep_start_s": start, "agent_joined": agent_joined,
            "audio_s": pcm.size / SR, "clips": clips, "messages": msgs}


async def main():
    stretches = pick_stretches(load_labels())
    res = []
    for i, (key, s, inside) in enumerate(stretches):
        print("stretch", i, key, round(s, 1), "labeled clips", len(inside), flush=True)
        r = await run_one(i, key, s, inside)
        s1 = [m for m in r["messages"] if m["topic"] == "system1"]
        print("  agent", r["agent_joined"], "system1 msgs", len(s1), "telemetry",
              sum(m["topic"] == "telemetry" for m in r["messages"]), flush=True)
        res.append(r)
        json.dump(res, open(OUT, "w"), indent=1)
    print("saved", OUT)

asyncio.run(main())
