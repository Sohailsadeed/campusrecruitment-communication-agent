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

Nothing here is wired into the existing `/analyze` route yet; that happens in P1 behind
`pipeline=v3` so v2 keeps working.
