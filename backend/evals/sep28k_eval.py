"""SEP-28k disfluency eval for JAM v3 (code-only detectors over Sarvam word timestamps).

Usage (inside jamv3_backend):  python -m evals.sep28k_eval --n 100 --seed 28
Needs SEP-28k_labels.csv and SEP-28k_episodes.csv in .eval_data/sep28k/ (Apple ml-stuttering-events-dataset).
Audio is downloaded per episode, cut to the 3 s clips, and kept in .eval_data (gitignored).
A label is positive when >=2 of 3 annotators marked it. Mapping to our signals:
  Interjection -> count_fillers > 0;  WordRep -> count_repeats > 0;  Block -> a pause >= BLOCK_GAP s inside speech.
Prolongation and SoundRep have no detector yet and are reported as uncovered.
"""
from __future__ import annotations

import argparse, csv, json, random, subprocess, time, urllib.request
from pathlib import Path

from app.jam_v3.stt import get_stt
import math

from app.jam_v3.audio import read_pcm
from app.jam_v3.windows import count_fillers, count_repeats, norm, pauses_between

ROOT = Path(__file__).resolve().parents[1] / ".eval_data" / "sep28k"
CLASSES = ("Interjection", "WordRep", "Block", "Fluent")
BLOCK_GAP = 0.5
SR = 16000


def load():
    eps = {}
    with open(ROOT / "SEP-28k_episodes.csv", encoding="utf-8", errors="replace") as f:
        for row in csv.reader(f):
            if len(row) >= 5:
                eps[(row[3].strip(), row[4].strip())] = row[2].strip()
    clips = []
    with open(ROOT / "SEP-28k_labels.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f, skipinitialspace=True):
            r = {k.strip(): v.strip() for k, v in r.items()}
            if any(int(r[k]) for k in ("PoorAudioQuality", "Music", "NoSpeech", "DifficultToUnderstand")):
                continue
            r["Fluent"] = r["NoStutteredWords"]
            clips.append(r)
    return eps, clips


def label_of(r):
    for c in ("Interjection", "WordRep", "Block"):
        if int(r[c]) >= 2:
            return c
    return "Fluent" if int(r["Fluent"]) >= 2 else None


def fetch(url, dst):
    if dst.exists() and dst.stat().st_size > 10000:
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as o:
            o.write(r.read())
        return dst.stat().st_size > 10000
    except Exception:
        dst.unlink(missing_ok=True)
        return False


def cut(src, r, dst):
    if not dst.exists():
        s = int(r["Start"]) / SR
        d = (int(r["Stop"]) - int(r["Start"])) / SR
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{s:.3f}", "-t", f"{d:.3f}", "-i", str(src),
                        "-ar", "16000", "-ac", "1", str(dst)], check=True)
    return dst


def gap_features(words, wav):
    """Per inter-word gap: duration, punctuation before it, fragment/repeat cue, loudness vs speech."""
    x, sr = read_pcm(wav)
    x = x.astype("float64")
    def rms(a, b):
        seg = x[max(0, int(a * sr)):max(int(a * sr) + 1, int(b * sr))]
        return math.sqrt(float((seg ** 2).mean())) if len(seg) else 0.0
    sp = [rms(w.start, w.end) for w in words if w.end > w.start] or [1e-9]
    ref = sorted(sp)[len(sp) // 2] or 1e-9
    out = []
    for a, b in zip(words, words[1:]):
        g = b.start - a.end
        if g < 0.15:
            continue
        na, nb = norm(a.text), norm(b.text)
        out.append({"dur": round(g, 3), "prev": a.text, "next": b.text,
                    "punct": a.text.rstrip()[-1:] in ".,?!;:",
                    "frag": bool(na) and len(na) < len(nb) and nb.startswith(na), "rep": bool(na) and na == nb,
                    "rel_db": round(20 * math.log10(max(rms(a.end, b.start), 1e-9) / ref), 1)})
    return out


def select(eps, clips, n, seed, max_eps, exclude=()):
    rng = random.Random(seed)
    by_ep = {}
    for r in clips:
        lab = label_of(r)
        if lab and f"{r['Show']}_{r['EpId']}_{r['ClipId']}.wav" not in exclude:
            by_ep.setdefault((r["Show"], r["EpId"]), []).append((lab, r))
    keys = sorted(by_ep)
    rng.shuffle(keys)
    quota = {c: n // len(CLASSES) for c in CLASSES}
    chosen, tried = [], 0
    (ROOT / "episodes").mkdir(parents=True, exist_ok=True)
    (ROOT / "clips").mkdir(parents=True, exist_ok=True)
    for k in keys:
        if not any(quota.values()) or tried >= max_eps:
            break
        need = [x for x in by_ep[k] if quota[x[0]]]
        if not need or k not in eps:
            continue
        tried += 1
        src = ROOT / "episodes" / f"{k[0]}_{k[1]}.mp3"
        if not fetch(eps[k], src):
            print("dead link", k, flush=True)
            continue
        rng.shuffle(need)
        for lab, r in need[:8]:  # spread classes across episodes and speakers
            if quota[lab]:
                quota[lab] -= 1
                chosen.append((lab, r, cut(src, r, ROOT / "clips" / f"{k[0]}_{k[1]}_{r['ClipId']}.wav")))
        print(f"ep {k} ok, quotas left {quota}", flush=True)
    return chosen, tried


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    return round(p, 3), round(rc, 3), round(2 * p * rc / (p + rc), 3) if p + rc else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=28)
    ap.add_argument("--max-eps", type=int, default=60)
    ap.add_argument("--tag", default="sep28k")
    ap.add_argument("--exclude", default="", help="rows json whose clips are held out (the test set)")
    a = ap.parse_args()
    exclude = {r["clip"] for r in json.loads(Path(a.exclude).read_text())} if a.exclude else set()
    eps, clips = load()
    chosen, tried = select(eps, clips, a.n, a.seed, a.max_eps, exclude)
    stt, rows = get_stt(), []
    for lab, r, wav in chosen:
        for attempt in range(2):
            try:
                t = stt.transcribe(wav)
                break
            except Exception as e:  # noqa: BLE001
                t = None
                err = str(e)[:120]
                time.sleep(2)
        if t is None:
            rows.append({"clip": wav.name, "label": lab, "error": err})
            continue
        w = t.words
        gaps = [p.dur for p in pauses_between(w, BLOCK_GAP)]
        rows.append({"clip": wav.name, "label": lab, "labels": {c: int(r[c]) for c in ("Interjection", "WordRep", "Block", "Prolongation", "SoundRep")},
                     "text": t.text, "n_words": len(w), "fillers": sum(count_fillers(w).values()),
                     "repeats": count_repeats(w), "max_gap": max(gaps, default=0.0),
                     "words": [[x.text, x.start, x.end] for x in w], "gaps": gap_features(w, wav)})
    ok = [x for x in rows if "error" not in x]
    pred = {"Interjection": lambda x: x["fillers"] > 0, "WordRep": lambda x: x["repeats"] > 0,
            "Block": lambda x: x["max_gap"] >= BLOCK_GAP}
    metrics = {}
    for c, f in pred.items():
        tp = sum(1 for x in ok if x["labels"][c] >= 2 and f(x))
        fp = sum(1 for x in ok if x["labels"][c] < 2 and f(x))
        fn = sum(1 for x in ok if x["labels"][c] >= 2 and not f(x))
        p, rc, f1 = prf(tp, fp, fn)
        metrics[c] = {"precision": p, "recall": rc, "f1": f1, "tp": tp, "fp": fp, "fn": fn, "positives": tp + fn}
    flu = [x for x in ok if x["label"] == "Fluent"]
    metrics["Fluent_false_alarm_rate"] = round(sum(1 for x in flu if any(f(x) for f in pred.values())) / len(flu), 3) if flu else None
    report = {"dataset": "SEP-28k", "n_clips": len(rows), "scored": len(ok), "stt_errors": len(rows) - len(ok),
              "episodes_tried": tried, "seed": a.seed, "block_gap_s": BLOCK_GAP, "stt": type(stt).__name__,
              "class_counts": {c: sum(1 for x in rows if x["label"] == c) for c in CLASSES},
              "metrics": metrics, "uncovered": ["Prolongation", "SoundRep"], "threshold": {"Interjection_f1": 0.60}}
    report["pass"] = metrics["Interjection"]["f1"] >= 0.60
    out = ROOT / "report"
    out.mkdir(exist_ok=True)
    (out / f"{a.tag}_report.json").write_text(json.dumps(report, indent=2))
    (out / f"{a.tag}_rows.json").write_text(json.dumps(rows, indent=1))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
