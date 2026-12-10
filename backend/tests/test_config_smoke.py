"""Smoke tests: settings load with defaults and honour environment overrides."""


def test_settings_defaults():
    from config import Settings

    s = Settings()
    assert s.app_name == "SpeakFlow API"
    assert s.emotion_target_sample_rate == 16000
    assert s.chroma_port == 8100


def test_settings_env_override(monkeypatch):
    from config import Settings

    monkeypatch.setenv("WHISPER_MODEL_NAME", "small")
    assert Settings().whisper_model_name == "small"
