"""SEP-28k stutter head: audEERING wav2vec2 embeddings + small torch classifier for
Prolongation, Block and SoundRep (multi-label, positive when >=2 of 3 annotators marked it).

Usage (inside jamv3_backend):  python -m evals.stutter_head [--epochs 60] [--seed 0]
Uses only episodes already in .eval_data/sep28k/episodes (no downloads). Split by show:
  train = StutterTalk + WomenWhoStutter, val = MyStutteringLife (early stop + thresholds),
  test  = HeStutters + HVSA (held-out shows).
Clips in the existing eval sets (test/dev/fresh99 rows) never enter training; the seed-28 test
set is scored separately (same shows as training for some clips, so that number is optimistic).
Embeddings are cached in .eval_data/sep28k/emb_w2v2.npz. No new deps.
"""
from __future__ import annotations

import argparse, csv, json, os, subprocess
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parents[1] / ".eval_data" / "sep28k"
CLASSES = ("Prolongation", "Block", "SoundRep")
TRAIN = {"StutterTalk", "WomenWhoStutter"}
VAL = {"MyStutteringLife"}
TEST = {"HeStutters", "HVSA"}
MODEL = "audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim"
LAYERS = (4, 8, 12)
SR = 16000


def clip_rows():
    eps = {p.stem for p in (ROOT / "episodes").glob("*.mp3") if p.stat().st_size > 10000}
    out = []
    with open(ROOT / "SEP-28k_labels.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f, skipinitialspace=True):
            r = {k.strip(): v.strip() for k, v in r.items()}
            if any(int(r[k]) for k in ("PoorAudioQuality", "Music", "NoSpeech", "DifficultToUnderstand")):
                continue
            if f"{r['Show']}_{r['EpId']}" in eps:
                out.append(r)
    return out


def load_episode(ep):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(ROOT / "episodes" / f"{ep}.mp3"),
                          "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def embed(rows):
    cache = ROOT / "emb_w2v2.npz"
    if cache.exists():
        z = np.load(cache, allow_pickle=True)
        if list(z["ids"]) == [cid(r) for r in rows]:
            return z["X"]
    from transformers import Wav2Vec2Model
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = Wav2Vec2Model.from_pretrained(MODEL).to(dev).eval()
    if dev == "cuda":
        m = m.half()
    X = np.zeros((len(rows), 2 * 1024 * len(LAYERS)), dtype=np.float32)
    by_ep = {}
    for i, r in enumerate(rows):
        by_ep.setdefault(f"{r['Show']}_{r['EpId']}", []).append(i)
    for n, (ep, idx) in enumerate(sorted(by_ep.items())):
        audio = load_episode(ep)
        for i in idx:
            a, b = int(rows[i]["Start"]), int(rows[i]["Stop"])
            x = audio[a:b]
            if len(x) < SR // 2:
                x = np.pad(x, (0, SR // 2 - len(x)))
            x = (x - x.mean()) / (x.std() + 1e-7)
            t = torch.from_numpy(x)[None].to(dev)
            with torch.no_grad():
                hs = m(t.half() if dev == "cuda" else t, output_hidden_states=True).hidden_states
            feats = []
            for L in LAYERS:
                h = hs[L][0].float()
                feats += [h.mean(0), h.std(0)]
            X[i] = torch.cat(feats).cpu().numpy()
        print(f"embedded {n + 1}/{len(by_ep)} episodes", flush=True)
    np.savez(cache, X=X, ids=np.array([cid(r) for r in rows]))
    return X


def cid(r):
    return f"{r['Show']}_{r['EpId']}_{r['ClipId']}.wav"


class Head(nn.Module):
    def __init__(self, d):
        super().__init__()
        self.net = nn.Sequential(nn.Dropout(0.2), nn.Linear(d, 256), nn.GELU(), nn.Dropout(0.3), nn.Linear(256, len(CLASSES)))

    def forward(self, x):
        return self.net(x)


def prf(y, p):
    tp = int(((y == 1) & (p == 1)).sum()); fp = int(((y == 0) & (p == 1)).sum()); fn = int(((y == 1) & (p == 0)).sum())
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(P, 3), "recall": round(R, 3), "f1": round(2 * P * R / (P + R), 3) if P + R else 0.0,
            "tp": tp, "fp": fp, "fn": fn, "positives": tp + fn}


def auc(y, s):
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return None
    order = np.argsort(np.concatenate([pos, neg]))
    ranks = np.empty(len(order)); ranks[order] = np.arange(1, len(order) + 1)
    return round(float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))), 3)


def score(Y, S, thr, fluent):
    out = {}
    for j, c in enumerate(CLASSES):
        out[c] = {**prf(Y[:, j], (S[:, j] >= thr[j]).astype(int)), "auc": auc(Y[:, j], S[:, j])}
    flag = (S >= np.array(thr)).any(1)
    out["Fluent_false_alarm_rate"] = round(float(flag[fluent].mean()), 3) if fluent.any() else None
    out["n"] = int(len(Y))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tag", default="stutter_head")
    a = ap.parse_args()
    torch.manual_seed(a.seed); np.random.seed(a.seed)
    rows = clip_rows()
    X = embed(rows)
    Y = np.array([[int(int(r[c]) >= 2) for c in CLASSES] for r in rows], dtype=np.float32)
    fluent = np.array([int(r["NoStutteredWords"]) >= 2 for r in rows])
    held = set()
    sets = {}
    for f in ("test_rows.json", "dev_rows.json", "fresh99_rows.json"):
        p = ROOT / "report" / f
        if p.exists():
            ids = {x["clip"] for x in json.loads(p.read_text())}
            held |= ids
            sets[f.split("_rows")[0]] = ids
    ids = np.array([cid(r) for r in rows])
    show = np.array([r["Show"] for r in rows])
    tr = np.isin(show, list(TRAIN)) & ~np.isin(ids, list(held))
    va = np.isin(show, list(VAL)) & ~np.isin(ids, list(held))
    te = np.isin(show, list(TEST))
    mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-6
    Xn = (X - mu) / sd
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    xt, yt = torch.tensor(Xn[tr], device=dev), torch.tensor(Y[tr], device=dev)
    xv = torch.tensor(Xn[va], device=dev)
    pw = torch.tensor((1 - Y[tr].mean(0)) / Y[tr].mean(0).clip(1e-3), device=dev)
    model = Head(X.shape[1]).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    lossf = nn.BCEWithLogitsLoss(pos_weight=pw)
    best, best_state = -1.0, None
    for ep in range(a.epochs):
        model.train()
        perm = torch.randperm(len(xt), device=dev)
        for i in range(0, len(xt), 64):
            b = perm[i:i + 64]
            opt.zero_grad(); loss = lossf(model(xt[b]), yt[b]); loss.backward(); opt.step()
        model.eval()
        with torch.no_grad():
            sv = torch.sigmoid(model(xv)).cpu().numpy()
        m = np.mean([auc(Y[va][:, j], sv[:, j]) or 0 for j in range(len(CLASSES))])
        if m > best:
            best, best_state, best_ep = m, {k: v.clone() for k, v in model.state_dict().items()}, ep
    model.load_state_dict(best_state); model.eval()
    with torch.no_grad():
        S = torch.sigmoid(model(torch.tensor(Xn, device=dev))).cpu().numpy()
    thr = []
    for j in range(len(CLASSES)):  # threshold that maximises F1 on the val show
        cands = np.unique(S[va][:, j])
        f1s = [prf(Y[va][:, j], (S[va][:, j] >= t).astype(int))["f1"] for t in cands]
        thr.append(float(cands[int(np.argmax(f1s))]))
    rep = {"model": MODEL, "layers": LAYERS, "pool": "mean+std", "seed": a.seed, "best_epoch": best_ep,
           "split": {"train": sorted(TRAIN), "val": sorted(VAL), "test": sorted(TEST)},
           "counts": {"train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum())},
           "train_positives": {c: int(Y[tr][:, j].sum()) for j, c in enumerate(CLASSES)},
           "thresholds": dict(zip(CLASSES, [round(t, 3) for t in thr])),
           "val": score(Y[va], S[va], thr, fluent[va]),
           "test_heldout_shows": score(Y[te], S[te], thr, fluent[te])}
    for name, s in sets.items():
        msk = np.isin(ids, list(s))
        if msk.any():
            rep[f"{name}_set (clips available locally)"] = score(Y[msk], S[msk], thr, fluent[msk])
    out = ROOT / "report"; out.mkdir(exist_ok=True)
    (out / f"{a.tag}_report.json").write_text(json.dumps(rep, indent=2))
    torch.save({"state": best_state, "mu": mu, "sd": sd, "thr": thr, "classes": CLASSES, "layers": LAYERS},
               ROOT / f"{a.tag}.pt")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
