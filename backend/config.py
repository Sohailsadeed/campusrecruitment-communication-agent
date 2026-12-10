"""Application configuration using pydantic-settings."""
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # App
    app_name: str = "SpeakFlow API"
    app_version: str = "0.1.0"
    debug: bool = False
    logs_dir: Path = LOGS_DIR

    # Database
    database_url: str = f"sqlite:///{BASE_DIR / 'speakflow.db'}"

    # Security — must be set via SECRET_KEY env var; no insecure default
    secret_key: str = "CHANGE_ME_SET_SECRET_KEY_ENV_VAR_IN_PRODUCTION"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    # CORS
    cors_origins: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "https://moistness-rigor-epiphany.ngrok-free.dev",
        "https://moistness-rigor-epiphany.ngrok-free.app",
    ]

    # File uploads
    upload_dir: Path = UPLOAD_DIR
    max_upload_size_mb: int = 200

    # Ollama / LLM
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:4b"
    llm_timeout_seconds: int = 60

    # Whisper
    whisper_model_name: str = "base"

    # Affective ML / audEERING Emotion Analysis
    emotion_model_id: str = "audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim"
    emotion_target_sample_rate: int = 16000

    # Technical Round (OpenRouter Nemotron / Ollama fallback, Redis, ChromaDB)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    chat_model: str = "openrouter/free"
    redis_url: str = "redis://localhost:6379"
    chroma_host: str = "localhost"
    chroma_port: int = 8100
    resume_upload_dir: Path = UPLOAD_DIR / "resumes"

    # ---- JAM v3 ---------------------------------------------------------------
    # STT: sarvam (dev/test), crisper (prod), faster_whisper (CPU fallback), fake (CI)
    stt_provider: str = "faster_whisper"
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "verbatim"
    sarvam_language_code: str = "en-IN"
    sarvam_rate_per_minute: float = 60  # Starter tier
    stt_cache_dir: Path = BASE_DIR / ".cache" / "stt"
    crisper_model_id: str = "nyrahealth/CrisperWhisper"

    # LLM for JAM v3 narrative: groq (dev), ollama (prod), openrouter
    llm_provider: str = "ollama"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-20b"

    # LiveKit (JAM v3 media path). MEDIA_TRANSPORT=livekit enables it; ws keeps v2.
    media_transport: str = "ws"
    livekit_url: str = "http://localhost:7880"          # server-side API
    livekit_public_url: str = "ws://localhost:7880"     # what the browser connects to
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_token_ttl_s: int = 600
    livekit_record: bool = True
    livekit_egress_dir: str = "/out"                    # path inside the egress container
    livekit_egress_host_dir: Path = UPLOAD_DIR / "livekit"  # same folder as seen by the backend

    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
