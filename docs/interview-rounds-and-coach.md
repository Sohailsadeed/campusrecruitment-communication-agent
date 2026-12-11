# Voice interview rounds, progress readiness, and the 7-day coach

## Voice-only interview rounds (Technical, HR, Guesstimate)
- The studios are voice-only. The browser publishes mic audio to a LiveKit room; there is no text answer box.
- `POST /api/livekit/interview-token` returns a token for room `iv-<round>-<id>`.
- `backend/agents/interview_stt_agent.py` (LiveKit agent `interview-stt`) subscribes to the candidate track, segments speech (`app/jam_v3/segmenter.py`), transcribes it, and sends finals on data topic `transcript`.
- Frontend hook: `frontend/src/hooks/useLiveKitTranscription.ts`.
- STT provider: `IV_STT_PROVIDER` (`sarvam` recommended; needs `SARVAM_API_KEY` in `backend/.env`). Compose service: `jamv3-stt-agent`.
- Technical questions target freshers and students (concept explanation, CS fundamentals).
- Report pages load audio through `mediaUrl()` in `frontend/src/api/client.ts`.

## Placement readiness ("N/4 rounds ready")
`GET /api/progress/placement-readiness` computes it on every request from each round's latest completed session:

| Round | Score used | Ready at |
|---|---|---|
| JAM | JAM v3 rubric `overall` from `jam_scores` (falls back to legacy clarity score) | >= 80 |
| Technical | session `overall_score` | >= 75 |
| Guesstimate | session `overall_score` | >= 75 |
| HR | session `overall_score` | >= 75 |

Status is `ready`, `in_progress` (attempted, below the bar), or `not_attempted`. Only the total (4) is fixed.

## 7-day roadmap agent
`POST /api/coach/generate-plan` (`app/services/coach/curriculum_agent.py`):
- Uses the most recent completed sessions per round: `COACH_RECENT_SESSIONS` (default 5). The response meta reports sessions considered vs total.
- JAM bottlenecks come from the JAM v3 rubric; trends compare the recent window with earlier sessions.
- LLM call uses JSON mode, `COACH_LLM_MAX_TOKENS` (default 8000), `reasoning_effort=low` for gpt-oss models, one retry, and `COACH_LLM_TIMEOUT_S` (default 45). On failure it falls back to a deterministic plan and logs the reason.
