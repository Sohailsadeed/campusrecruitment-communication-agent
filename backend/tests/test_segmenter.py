import numpy as np

from app.jam_v3.segmenter import SR, UtteranceSegmenter, transcribe_pcm, wav_bytes


def _tone(s, amp=0.2):
    t = np.arange(int(s * SR)) / SR
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def _sil(s):
    return np.random.default_rng(0).normal(0, 1e-4, int(s * SR)).astype(np.float32)


def test_two_utterances_split_on_silence():
    seg = UtteranceSegmenter(silence_s=0.6)
    audio = np.concatenate([_sil(0.5), _tone(1.0), _sil(1.0), _tone(0.8), _sil(1.0)])
    out = []
    for i in range(0, len(audio), 320):  # 20 ms frames like WebRTC
        out += seg.push(audio[i:i + 320])
    assert len(out) == 2
    (a1, s1, e1), (a2, s2, e2) = out
    assert 0.1 <= s1 <= 0.5 and e1 > 1.5 and s2 > e1 - 0.1
    assert seg.flush() is None


def test_flush_returns_trailing_speech():
    seg = UtteranceSegmenter(silence_s=0.9)
    assert seg.push(np.concatenate([_sil(0.3), _tone(1.0)])) == []
    tail = seg.flush()
    assert tail is not None and len(tail[0]) >= SR * 0.9


def test_max_length_cut_and_noise_ignored():
    seg = UtteranceSegmenter(max_s=2.0)
    out = seg.push(_tone(5.0))
    assert len(out) == 2
    seg2 = UtteranceSegmenter()
    assert seg2.push(_sil(3.0)) == [] and seg2.flush() is None


def test_transcribe_pcm_uses_wav():
    class Fake:
        def transcribe(self, path):
            data = path.read_bytes()
            assert data[:4] == b"RIFF"
            return type("T", (), {"text": " hello world "})()

    assert transcribe_pcm(Fake(), _tone(0.5)) == "hello world"
    assert wav_bytes(_tone(0.1))[:4] == b"RIFF"
