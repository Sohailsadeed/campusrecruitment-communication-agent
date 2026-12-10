"""STT adapter factory. Provider comes from settings.stt_provider (env STT_PROVIDER)."""
from __future__ import annotations

from app.jam_v3.stt.base import SpeechToText


def get_stt(settings=None) -> SpeechToText:
    if settings is None:
        from config import settings as _s

        settings = _s
    provider = settings.stt_provider.lower()
    if provider == "sarvam":
        from app.jam_v3.stt.cache import TranscriptCache
        from app.jam_v3.stt.sarvam import SarvamSTT

        return SarvamSTT(
            settings.sarvam_api_key,
            model=settings.sarvam_stt_model,
            mode=settings.sarvam_stt_mode,
            language_code=settings.sarvam_language_code,
            rate_per_minute=settings.sarvam_rate_per_minute,
            cache=TranscriptCache(settings.stt_cache_dir),
        )
    if provider == "crisper":
        from app.jam_v3.stt.crisper import CrisperWhisperSTT

        return CrisperWhisperSTT(settings.crisper_model_id)
    if provider == "faster_whisper":
        from app.jam_v3.stt.fallback import FasterWhisperSTT

        return FasterWhisperSTT(settings.whisper_model_name)
    if provider == "fake":
        from app.jam_v3.stt.fake import FakeSTT

        return FakeSTT()
    raise ValueError(f"Unknown STT_PROVIDER: {settings.stt_provider!r}")


__all__ = ["SpeechToText", "get_stt"]
