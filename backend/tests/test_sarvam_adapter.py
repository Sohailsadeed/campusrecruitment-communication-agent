import json

import pytest

from app.jam_v3.stt.cache import TranscriptCache
from app.jam_v3.stt.ratelimit import TokenBucket
from app.jam_v3.stt.sarvam import SarvamError, SarvamSTT
from tests.audio_utils import speechy_wav


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body or {}
        self.headers = headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class FakeSession:
    """Returns queued responses; records every request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, headers=None, files=None, data=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "data": data, "json": json})
        return self.responses.pop(0)


def ok(words, text="x"):
    return Resp(200, {"transcript": text, "language_code": "en-IN",
                      "words": [{"text": w, "start": s, "end": e} for w, s, e in words]})


def make(tmp_path, responses, **kw):
    sess = FakeSession(responses)
    stt = SarvamSTT("test-key", session=sess, cache=TranscriptCache(tmp_path / "cache"),
                    bucket=TokenBucket(6000), sleep=lambda s: None, **kw)
    return stt, sess


def test_request_shape_and_word_offsets(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(speechy_wav(40))
    stt, sess = make(tmp_path, [ok([("um", 0.1, 0.3)], "um"), ok([("so", 0.5, 0.7)], "so")])
    t = stt.transcribe(wav, keyterms=["LiveKit"])
    assert len(sess.calls) == 2
    c = sess.calls[0]
    assert c["url"] == "https://api.sarvam.ai/speech-to-text"
    assert c["headers"] == {"api-subscription-key": "test-key"}
    assert c["data"]["model"] == "saaras:v4"
    assert c["data"]["mode"] == "verbatim"
    assert c["data"]["timestamp_granularity"] == "word"
    assert json.loads(c["data"]["keyterms"]) == ["LiveKit"]
    assert t.text == "um so"
    assert t.words[0].start == 0.1
    second_offset = t.words[1].start - 0.5
    assert 20 < second_offset <= 29.0  # shifted by first chunk's length
    assert t.meta["chunks"] == 2


def test_cache_prevents_second_bill(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(speechy_wav(5))
    stt, sess = make(tmp_path, [ok([("hi", 0, 0.2)])])
    first = stt.transcribe(wav)
    second = stt.transcribe(wav)
    assert len(sess.calls) == 1
    assert not first.cache_hit and second.cache_hit
    assert second.words == first.words


def test_429_backoff_then_success(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(speechy_wav(5))
    stt, sess = make(tmp_path, [Resp(429, headers={"Retry-After": "1"}), Resp(503), ok([("hi", 0, 0.2)])])
    t = stt.transcribe(wav)
    assert len(sess.calls) == 3 and t.words[0].text == "hi"


def test_hard_error_raises(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(speechy_wav(5))
    stt, _ = make(tmp_path, [Resp(400, {"error": "bad"})])
    with pytest.raises(SarvamError):
        stt.transcribe(wav)


def test_missing_key_rejected():
    with pytest.raises(SarvamError):
        SarvamSTT("")
