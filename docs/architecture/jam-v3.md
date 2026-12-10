# JAM v3 — Low-level architecture
Status: approved 2026-12-10. Dev LLM: Groq API; prod LLM: local Ollama. Source diagrams are Mermaid; PNGs rendered for review.

## 1. Deployment & component view

```mermaid
flowchart LR
  subgraph Client["Browser - React 18 + Vite"]
    UI["JAM Studio<br/>RecordingPage.tsx"]
    LKC["livekit-client SDK<br/>useLiveKitRoom hook"]
    HUD["Live HUD<br/>LiveConfidenceNeedle + WindowTimeline"]
    WSF["Fallback: useLiveTelemetryStream<br/>WebSocket, kept behind flag"]
  end

  subgraph Edge["Media plane"]
    LKS["LiveKit Server<br/>docker livekit/livekit-server<br/>:7880 ws, :7881 tcp, UDP 50000-60000"]
    EGR["LiveKit Egress<br/>TrackEgress: audio .ogg + video .webm"]
  end

  subgraph API["FastAPI backend :8000"]
    TOK["POST /api/livekit/token<br/>JWT grant: room=jam-sid, publish mic+cam"]
    WH["POST /api/livekit/webhook<br/>egress_ended -> enqueue job"]
    SESS["/api/sessions + /analyze?pipeline=v3"]
    WIN["GET /api/sessions/sid/windows"]
  end

  subgraph Workers["Python workers"]
    AGT["LiveKit Agent worker<br/>livekit-agents: JamTelemetryAgent<br/>subscribes audio track"]
    RQW["RQ worker: jam_v3 pipeline<br/>post-session batch analysis"]
  end

  subgraph Models["Model layer"]
    STT{{"STT adapter<br/>dev: Sarvam saaras:v4 API<br/>prod: CrisperWhisper local GPU"}}
    AFF["audEERING wav2vec2 MSP-dim"]
    PRS["Praat-Parselmouth"]
    VAD["Silero VAD"]
    STU["Stutter head<br/>SEP-28k trained"]
    GBM["LightGBM window-state"]
    S1["System-1 text judge<br/>bekko-400m or classone-2b"]
    LLM["Ollama qwen3.5:4b<br/>schema-constrained narrative"]
  end

  subgraph Data["State"]
    PG[("PostgreSQL 17")]
    RD[("Redis 7<br/>RQ queue + live ring buffer + rate bucket")]
    OBJ[("Object store<br/>local volume or MinIO S3")]
    CH[("ChromaDB")]
  end

  UI --> LKC
  LKC -- "token" --> TOK
  LKC == "WebRTC mic+cam" ==> LKS
  LKS == "audio track" ==> AGT
  AGT -- "data msg topic=telemetry every 2.5 s" --> LKS
  LKS -- "data msg" --> HUD
  LKS --> EGR --> OBJ
  EGR -- "webhook" --> WH --> RD --> RQW
  AGT --> VAD & AFF & PRS
  AGT --> RD
  RQW --> STT & VAD & AFF & PRS & STU & GBM & S1 & LLM
  RQW --> OBJ
  RQW --> PG
  SESS --> PG
  WIN --> PG
  WSF -. "fallback" .-> SESS
```

## 2. LiveKit real-time telemetry (sequence)

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser livekit-client
  participant A as FastAPI
  participant L as LiveKit Server
  participant G as JamTelemetryAgent worker
  participant R as Redis
  B->>A: POST /api/sessions round=jam -> session_id
  B->>A: POST /api/livekit/token session_id
  A-->>B: access token room=jam-sid identity=user-uid ttl=10m
  B->>L: connect + publish mic Opus 48k and cam VP8
  L->>G: dispatch agent to room jam-sid
  A->>L: StartTrackEgress audio + video to object store
  loop every 20 ms audio frame
    L->>G: AudioFrame 48 kHz
    G->>G: resample 16 kHz mono, push to 5 s ring buffer
  end
  loop every 2.5 s hop
    G->>G: Silero VAD speech mask
    par affect
      G->>G: audEERING A D V on 5 s window
    and prosody
      G->>G: Parselmouth F0 SD, jitter, shimmer, HNR
    end
    G->>G: speaker-baseline z-scores, first 8 s calibrates
    G->>G: live rules: WPM est, freeze over 1.5 s, nudge
    G->>R: RPUSH live:sid window point
    G->>L: publishData topic=telemetry JSON under 1 KB
    L-->>B: data message -> HUD needle and nudge
  end
  B->>A: PATCH /api/sessions/sid status=recorded
  B->>L: disconnect
  L->>A: webhook egress_ended file paths
  A->>R: enqueue jam_v3.run sid
```

## 3. Post-session JAM v3 pipeline

```mermaid
flowchart TD
  IN["egress files<br/>audio.ogg + video.webm"] --> RS["resample 16 kHz mono<br/>raw.wav"]
  RS --> SNR{"SNR estimate<br/>below 20 dB?"}
  SNR -- yes --> DN["DNS64 denoise<br/>clean.wav"]
  SNR -- no --> CL["clean.wav = raw.wav"]
  DN --> STTA
  CL --> STTA
  subgraph STTA["STT adapter - SpeechToText protocol"]
    direction TB
    SEL{"settings.STT_PROVIDER"}
    SEL -- sarvam --> SV["SarvamSTT<br/>cache lookup sha256 audio<br/>split at VAD pause into chunks of 30 s max<br/>token bucket 60 req per min, 429 backoff<br/>mode=verbatim, timestamp_granularity=word<br/>offset chunk 2 word times"]
    SEL -- crisper --> CW["CrisperWhisperSTT<br/>local GPU, verbatim, word ts"]
    SEL -- faster_whisper --> FW["FasterWhisperSTT<br/>CPU fallback"]
  end
  STTA --> WRD["Transcript contract<br/>words: text, start, end, prob<br/>provider, model, cache_hit"]
  WRD --> WINS["Windowing<br/>5 s window, 2.5 s hop; 3 s for stutter"]
  RS --> WINS
  WINS --> F1["Code metrics<br/>WPM, fillers, repeats, pauses micro/hesitation/freeze, MATTR"]
  WINS --> F2["Parselmouth on raw"]
  WINS --> F3["audEERING A D V on raw"]
  WINS --> F4["Stutter head 3 s windows"]
  IN --> F5["MediaPipe gaze + head, utterance-aligned"]
  F1 & F2 & F3 & F4 & F5 --> FV["WindowFeatures vector<br/>speaker-baseline normalised"]
  FV --> G1["LightGBM -> state<br/>confident, steady, hesitant, nervous, rushing, stalled"]
  WRD --> S1["System-1 text judge<br/>on-topic, coherent, clear claim"]
  G1 & S1 --> SC["Scorer - pure code<br/>6 dimensions 0-100 + evidence window ids<br/>legacy_score kept"]
  SC --> NR["Ollama qwen3.5:4b<br/>JSON-schema narrative + drills"]
  NR --> DB[("Postgres: transcriptions, jam_windows, jam_scores")]
  SC --> DB
  NR --> MEM["Mem0 cross-session skill memory<br/>weakest dimension per user"]
```

## 4. Data model (new/changed tables)

```mermaid
erDiagram
  users ||--o{ sessions : owns
  sessions ||--o| transcriptions : has
  sessions ||--o{ jam_windows : "5 s windows"
  sessions ||--o| jam_scores : "6 dims"
  sessions ||--o| livekit_rooms : "media"
  transcriptions }o--|| stt_cache : "audio sha256"
  sessions {
    int id PK
    int user_id FK
    string round_type
    string pipeline_version "v2 or v3"
    string status
    json report
  }
  transcriptions {
    int id PK
    int session_id FK
    text text
    json words "text start end prob"
    string provider "sarvam crisper faster_whisper"
    string model
    float confidence
  }
  jam_windows {
    int id PK
    int session_id FK
    int idx
    float start_s
    float end_s
    json metrics "wpm fillers pauses f0 jitter hnr"
    float arousal
    float dominance
    float valence
    json stutter
    string state
    float state_conf
    float nudge_p
    int coherence
  }
  jam_scores {
    int session_id PK
    float fluency
    float pace
    float pausing
    float prosody
    float confidence
    float content
    float legacy_score
    json evidence
  }
  livekit_rooms {
    int session_id PK
    string room_name
    string egress_audio_id
    string egress_video_id
    string audio_uri
    string video_uri
  }
  stt_cache {
    string audio_sha256 PK
    string provider
    json words
    datetime created_at
  }
```

## 5. CI pipeline

```mermaid
flowchart LR
  PR["push or PR to feat/jam-v3"] --> L1["lint<br/>ruff + mypy backend<br/>eslint + tsc frontend"]
  L1 --> T1["backend unit tests<br/>pytest, models mocked<br/>contracts, scorer, windowing, STT splitter"]
  L1 --> T2["frontend tests<br/>vitest + vite build"]
  T1 --> T3["integration<br/>services: postgres, redis<br/>API + RQ job on fixture clip<br/>STT_PROVIDER=fake"]
  T2 --> T3
  T3 --> T4["docker build<br/>backend, agent, worker images"]
  T3 --> T5["license + secret scan<br/>models.lock.yaml, gitleaks"]
  N["nightly + manual"] --> E1["golden-set eval<br/>STT_PROVIDER=sarvam, SARVAM_API_KEY secret<br/>filler recall, word boundary error"]
  N --> E2["SEP-28k + POM evals<br/>GPU runner or skipped"]
  E1 & E2 --> REP["eval report artifact<br/>fail if below spec thresholds"]
```

