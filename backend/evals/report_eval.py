"""Post-session v3 report (app.jam_v3.pipeline.run, same as the worker after egress) on the 3 held-out
SEP-28k 60 s stretches used by rt_replay; timed events are scored against the clip labels."""
import json, subprocess, sys, time
sys.path.insert(0, "/app")
from pathlib import Path
from app.jam_v3 import pipeline

R = json.load(open("/app/.eval_data/sep28k/report/rt_replay_after.json"))
OUT = "/app/.eval_data/sep28k/report/report_eval.json"
res = []
P = lambda c, k: c[k] >= 2
for r in R:
    wav = Path(f"/tmp/{r['episode']}.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(r["ep_start_s"]), "-t", "60", "-i",
                    f"/app/.eval_data/sep28k/episodes/{r['episode']}.mp3", "-ac", "1", "-ar", "16000", str(wav)], check=True)
    t0 = time.time()
    rep = pipeline.run(wav, topic="Talk about your experience with stuttering")
    dt = time.time() - t0
    sess = rep.get("session", {})
    ev = sess.get("stutter_events") or []
    clips = r["clips"]
    def lab(c):
        return [k for k in ("Interjection", "WordRep", "Block", "Prolongation", "SoundRep", "NaturalPause") if P(c, k)]
    # each labeled stutter/filler clip: did the report put any timed event in it?
    hits = {}
    for c in clips:
        for k in lab(c):
            h = hits.setdefault(k, [0, 0]); h[1] += 1
            if any(c["t0"] - 0.3 <= float(e.get("start", e.get("t", -9))) <= c["t1"] + 0.3 for e in ev):
                h[0] += 1
    print("==", r["episode"], f"{dt:.1f}s", "keys", sorted(rep.keys()))
    print(" scores", json.dumps(rep.get("scores"))[:400])
    print(" session", {k: v for k, v in sess.items() if not isinstance(v, (list, dict))})
    print(" stutter_events", json.dumps(ev)[:300])
    print(" label coverage by events", hits)
    print(" narrative", json.dumps(rep.get("narrative"))[:700])
    res.append({"episode": r["episode"], "secs": dt, "report": rep, "hits": hits})
json.dump(res, open(OUT, "w"), indent=1, default=str)
print("saved", OUT)
