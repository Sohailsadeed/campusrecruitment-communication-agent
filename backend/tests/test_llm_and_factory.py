import pytest

from app.jam_v3.llm import JsonLLM, LLMError, get_llm
from app.jam_v3.stt import get_stt
from config import Settings
from tests.audio_utils import speechy_wav
from tests.test_sarvam_adapter import FakeSession, Resp


def test_groq_request_and_json_parse():
    sess = FakeSession([Resp(200, {"choices": [{"message": {"content": '```json\n{"score": 72}\n```'}}]})])
    llm = JsonLLM("groq", model="openai/gpt-oss-20b", api_key="k", base_url="https://api.groq.com/openai/v1",
                  session=sess, sleep=lambda s: None)
    assert llm.complete_json("sys", "user") == {"score": 72}
    assert sess.calls[0]["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert sess.calls[0]["headers"] == {"Authorization": "Bearer k"}


def test_groq_needs_key():
    with pytest.raises(LLMError):
        JsonLLM("groq", model="m", api_key="")


def test_factories_follow_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("STT_PROVIDER", "fake")
    s = Settings()
    assert get_llm(s).provider == "groq" and get_llm(s).model == "openai/gpt-oss-20b"
    wav = tmp_path / "a.wav"
    wav.write_bytes(speechy_wav(2))
    t = get_stt(s).transcribe(wav)
    assert t.provider == "fake" and len(t.words) == 5


def test_unknown_provider():
    with pytest.raises(ValueError):
        get_stt(Settings(stt_provider="nope"))
