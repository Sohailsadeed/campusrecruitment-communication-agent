"""SEP-28k NaturalPause eval for the Pausing dimension's rules (windows.py thresholds), on cached STT words.
No new STT: reuses the word timestamps already in .eval_data/sep28k/report/*_rows.json."""
import csv, json, glob, os
from app.jam_v3.windows import HESITATION_PAUSE, FREEZE_PAUSE
R = '/app/.eval_data/sep28k/'
lab = {}
for r in csv.DictReader(open(R + 'SEP-28k_labels.csv'), skipinitialspace=True):
    r = {k.strip(): v.strip() for k, v in r.items()}
    lab[f"{r['Show']}_{r['EpId']}_{r['ClipId']}.wav"] = r
rows = {}
for f in sorted(glob.glob(R + 'report/*_rows.json')):
    for x in json.load(open(f)):
        if x.get('words') is not None and x['clip'] in lab:
            rows.setdefault(x['clip'], x)
rows = list(rows.values())
CLIP = 3.0
def gaps(x, edges):
    w = x['words']; g = [b[1] - a[2] for a, b in zip(w, w[1:])]
    if edges:
        g += [w[0][1], CLIP - w[-1][2]] if w else [CLIP]
    return g
def prf(tp, fp, fn):
    P = tp / (tp + fp) if tp + fp else 0; Rr = tp / (tp + fn) if tp + fn else 0
    return dict(P=round(P, 3), R=round(Rr, 3), F1=round(2 * P * Rr / (P + Rr), 3) if P + Rr else 0, tp=tp, fp=fp, fn=fn)
y = [int(lab[x['clip']]['NaturalPause']) >= 2 for x in rows]
blk = [int(lab[x['clip']]['Block']) >= 2 for x in rows]
flu = [int(lab[x['clip']]['NoStutteredWords']) >= 2 for x in rows]
out = {'n_clips': len(rows), 'naturalpause_pos': sum(y), 'block_pos': sum(blk), 'both_np_and_block': sum(a and b for a, b in zip(y, blk)),
       'app_thresholds': {'hesitation_s': HESITATION_PAUSE, 'freeze_s': FREEZE_PAUSE}, 'sweep': {}}
for edges in (False, True):
    for t in (0.3, 0.5, 0.8, 1.0, 1.5):
        pred = [max(gaps(x, edges), default=0) >= t for x in rows]
        tp = sum(p and a for p, a in zip(pred, y)); fp = sum(p and not a for p, a in zip(pred, y)); fn = sum(a and not p for p, a in zip(pred, y))
        # of the clips the rule flags, how many did annotators call a Block (stutter) vs a natural pause
        flagged = [i for i, p in enumerate(pred) if p]
        out['sweep'][f"{'interior+edges' if edges else 'interior'}@{t}s"] = dict(
            prf(tp, fp, fn), flagged=len(flagged),
            flagged_natural=sum(y[i] for i in flagged), flagged_block=sum(blk[i] for i in flagged),
            flagged_neither=sum(not y[i] and not blk[i] for i in flagged),
            fluent_clips_flagged=round(sum(flu[i] for i in flagged) / max(1, sum(flu)), 3))
json.dump(out, open(R + 'report/naturalpause_report.json', 'w'), indent=1)
print(json.dumps(out, indent=1))
