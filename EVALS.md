# JAM v3 Evaluations

How we check that JAM v3 measures what it claims to, and what we found. Each eval has a script in `backend/evals/` and writes its report to `backend/.eval_data/` (gitignored, because the datasets are licensed and must not be committed).

| # | Eval | Dataset | What it checks | Headline result |
|---|---|---|---|---|
| 1 | Disfluency detectors | SEP-28k (Apple) | Fillers, word repetitions and blocks in 3 s clips | Interjection F1 .79, WordRep F1 .81, Block F1 .29 (test) |
| 2 | Stutter head | SEP-28k | Learned detector for Prolongation, Block and SoundRep | Held-out shows AUC .75 / .76 / .79 |
| 3 | NaturalPause | SEP-28k | The Pausing rules' hesitation and freeze thresholds | Underpowered (20 positives); thresholds left as they are |
| 4 | Realtime replay | SEP-28k episodes via LiveKit | System-1 live nudges: timing and whether they're right | Used to tune nudge rules (commit a68e4fc) |
| 5 | Post-session report | 3 held-out 60 s SEP-28k stretches | End-to-end report and timed events | ~17 s per minute of audio, mostly the affect model |
| 6 | **Examiner agreement** | **S&I Corpus 2025, dev, part 3** | **Do our scores rank speakers like real examiners?** | **Overall r .36 to .47 after calibration** |

---

## Shared approach

- **Labels come from people, not from us.** SEP-28k clips count as positive when at least 2 of 3 annotators marked the event. S&I clips carry the examiner's holistic mark.
- **No leakage.** SEP-28k is split by podcast show, and the test shows (HeStutters, HVSA) are never used for tuning. Seeds are fixed (dev seed 7, test seed 28).
- **Licence rules.** S&I audio and text stay on the local machine. STT is either local (CrisperWhisper) or a no-retention API (Sarvam saaras:v4, dev split only). The LLM narrative is switched off for S&I so no corpus text reaches a third-party LLM. Reports keep numbers only.
- **Code-only detectors first.** Fillers, repeats and pauses are computed from STT word timestamps (`app/jam_v3/windows.py`). A model is added only where rules can't reach.

---

## 1. Disfluency detectors (SEP-28k)

`python -m evals.sep28k_eval --n 100 --seed 28`

100 clips per run, balanced 25/25/25/25 across Interjection, WordRep, Block and Fluent. Sarvam word timestamps feed the same functions the app uses: `count_fillers`, `count_repeats`, and a pause of 0.5 s or more inside speech for Block.

| Class | Dev P / R / F1 | Test P / R / F1 |
|---|---|---|
| Interjection (fillers) | .71 / .80 / .76 | .83 / .76 / .79 |
| WordRep (repeats) | 1.00 / .65 / .79 | .88 / .75 / .81 |
| Block | .36 / .48 / .41 | .24 / .37 / .29 |
| Fluent false-alarm rate | .12 | .44 |

Fillers and repeats are reliable (the pass bar was Interjection F1 ≥ .60). Blocks can't be told apart from ordinary pauses using timestamps alone, which led to eval 2.

## 2. Stutter head (SEP-28k)

`python -m evals.stutter_head`

audEERING wav2vec2 embeddings (layers 4, 8 and 12, mean and std pooled) feed a small MLP, multi-label for Prolongation, Block and SoundRep. Training uses StutterTalk and WomenWhoStutter (1,769 clips). Validation and thresholds use MyStutteringLife (395 clips). The test set is held-out shows (535 clips).

| Class | Held-out P / R / F1 | AUC |
|---|---|---|
| Prolongation | .35 / .40 / .37 | .75 |
| Block | .23 / .68 / .35 | .76 |
| SoundRep | .40 / .39 / .40 | .79 |

It covers the three classes rules can't see, with moderate accuracy. The fluent false-alarm rate is .28, so it's reported as evidence and isn't used to penalise.

## 3. NaturalPause (SEP-28k)

`python -m evals.naturalpause_eval`

This reuses cached STT words (no new STT) on 300 clips and sweeps the pause threshold against NaturalPause labels. There were only 20 positives, so the result is underpowered. The best interior-gap F1 was .23 at 0.5 s; at the app's 0.8 s hesitation threshold, 11% of fluent clips are flagged. We kept 0.8 s for hesitation and 1.5 s for a freeze.

## 4. Realtime System-1 replay

`python /tmp/rt_replay.py [n]` inside `jamv3_agent`, then `python -m evals.rt_analyze`

A fake speaker streams held-out SEP-28k stretches into LiveKit at live pace while the real coaching agent runs. Each live nudge (`fewer_fillers`, `keep_talking`, `on_track` and others) is matched against the labelled clips in its window, along with its latency. This drove the rule fixes: a nudge must match its rule's state, fillers trigger at 2 per 10 s, there's a live "like" rule, and repeats no longer trigger `speed_up`.

## 5. Post-session report

`python -m evals.report_eval`

This runs the full post-session pipeline on three 60 s held-out stretches and checks the report's timed events against the labels. A typical run takes about 17 s per minute of audio: about 15 s for the affect model and under 2 s for everything else.

## 6. Examiner agreement (S&I Corpus 2025)

Scripts: `eval_clips/sandi_eval.py` (scoring) and `sandi_corr.py` (correlation). They live outside the repo, beside the licensed audio.

**Question:** when an examiner gives a higher holistic mark, does JAM v3 give a higher score?

**Setup.** Dev split, part 3 (a 1-minute opinion answer to a prompt, the closest match to JAM), with 438 clips available. We scored 171 before the STT credits ran out. STT was Sarvam saaras:v4 (verbatim, en-IN); the LLM was off. We measured Pearson and Spearman correlation between each score and the examiner mark (mean 4.12, sd 0.74). The two came out within .02 of each other, so we report Pearson.

**Reading r.** 0 means no link. .3 is weak to moderate. .5 is solid for automatic speech scoring. About .8 matches the level at which two human examiners agree.

| Score | r with examiner mark |
|---|---|
| Pausing (phonation-time ratio) | **.51** |
| Word count | .50 |
| Sustained speech (new) | .46 |
| Pace | .37 |
| Confidence | .28 |
| Content | .18 |
| Fluency (SSI-4) | .10 |
| Prosody | .00 |
| Relevance | .02 |
| **Overall, original weights** | **.36** |
| **Overall, calibrated weights** | **.47** |

**What we changed** (commit 62d64c5):
- We added a **Sustained speech** dimension: words per minute over the whole turn, with 150 wpm scoring 100. Unlike Pace, it never penalises fast speech, and it tracks examiners better (.46 against .37).
- We re-weighted Overall to pausing .30, sustain .20, pace .15, confidence .15, and fluency, prosody, content and relevance .05 each. With 5-fold cross-validation, a free fit reaches about .51, so .47 with round weights isn't overfitting much.

**Topic relevance** is a separate check. MiniLM cosine between the answer and its own prompt averaged .70, against .41 for a random other prompt, and the own prompt won in 166 of 171 clips (97%). Almost everyone in the corpus stayed on topic, so relevance doesn't predict the mark. It's kept as an off-topic flag, not as a grade.

**Why fluency and prosody miss.** SSI-4 fluency measures stuttering, and most L2 learners don't stutter, so it barely varies with proficiency. Prosody (pitch stability) reflects voice more than skill. Both stay in the report as feedback but carry little weight in Overall.

**Limits.**
- 171 of 438 dev clips, one task type (part 3), and no eval split yet. Re-check on the eval split before treating these weights as final.
- The weights are fitted and tested on the same dev clips (cross-validated, but still the same pool).
- `sustain` and `relevance` aren't persisted to the database yet; that needs a migration.

**Next.** Finish the dev split, run the eval split (Sarvam top-up or local CrisperWhisper), and add a migration for the new columns.
