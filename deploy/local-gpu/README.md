# Local GPU dev stack (JAM v3)

Runs the backend, LiveKit agent and RQ worker in Docker with CUDA torch, next to LiveKit + egress.
Useful on Windows where Smart App Control blocks unsigned native wheels, and anywhere you want the GPU.
Tested on Windows 11 + Docker Desktop (WSL2) + RTX 5050 Laptop (8 GB, sm_120).

First copy `backend/requirements.txt` to `deploy/local-gpu/req-local.txt` and set `mediapipe>=0.10.18,<0.11` (py3.12 wheels).

```bash
docker compose --env-file .env -f docker-compose.services.yml -f deploy/local-gpu/compose.gpu.yml --profile livekit build jamv3-backend
docker compose --env-file .env -f docker-compose.services.yml -f deploy/local-gpu/compose.gpu.yml --profile livekit up -d
```

Notes
- torch comes from the `cu128` index (RTX 50xx needs sm_120). The last build step fails if anything replaced it.
- `openai-whisper==20231117` pins `triton<3`, which silently downgrades torch to 2.3.1 (no sm_120).
  It is installed with `--no-deps` and filtered out of the requirements file.
- The worker's entry point is the module `app.jam_v3.worker` (RQ SimpleWorker, no fork per job) and warms audEERING at
  startup, so the first session is as fast as the rest. The agent warms in `prewarm` and keeps
  `JAM_AGENT_IDLE_PROCS=1` (each idle process holds its own ~1.3 GB model copy).
- Redis points at `host.docker.internal:6379`; set `LIVEKIT_NODE_IP` to your LAN IP in `.env`.
- Cancelling a build: a killed CLI does not stop BuildKit, and a stale build can re-tag the image when it
  finishes. Check `torch.__version__` in each container after a rebuild.
