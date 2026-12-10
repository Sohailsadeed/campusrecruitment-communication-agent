# jam_v3

JAM round v3 modules (see `docs/architecture/jam-v3.md`).

- `contracts.py`: typed data passed between stages (`Word`, `Transcript`).
- `stt/`: speech-to-text adapter. `get_stt()` picks the provider from `STT_PROVIDER`:
  - `sarvam` (dev/test): Sarvam `saaras:v4`, verbatim mode, word timestamps. Audio is split
    into chunks of at most 30 s at quiet points, sent through a 60 req/min token bucket with
    429 backoff, and cached by audio SHA-256 so a clip is never billed twice.
  - `crisper` (prod): CrisperWhisper run locally via `transformers`.
  - `faster_whisper`: CPU fallback using the existing service.
  - `fake`: deterministic output for tests and CI.
- `llm.py`: one JSON chat call for every provider (`groq` dev, `ollama` prod, `openrouter`).

- `pipeline.py` (P1 slice): egress OGG -> 16 kHz WAV (+SNR; DNS64 gated off pending licence) ->
  STT words -> 5 s / 2.5 s windows -> code metrics (`windows.py`) -> per-window Parselmouth +
  audEERING -> six-dimension scorer + v2 legacy score (`scorer.py`) -> JSON narrative via the LLM
  (`narrative.py`). A failed stage is recorded as `unavailable`, never a crash.
- `jobs.process_session` runs it on the RQ queue `jam_v3` after `egress_ended`, writes
  `uploads/livekit/jam-<live_id>/v3_report.json`, and `persist.py` links it to the DB session whose
  `round_metadata.live_session_id` matches (from the job or from v2 `/analyze`, whichever is last).
- Read it back: `GET /api/sessions/{id}/v3` (scores, narrative, stages) and `GET /api/sessions/{id}/windows`.
