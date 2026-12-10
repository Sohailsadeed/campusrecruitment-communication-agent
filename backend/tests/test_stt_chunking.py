from app.jam_v3.stt.chunking import read_wav, split_wav
from tests.audio_utils import speechy_wav


def test_short_clip_is_one_chunk():
    chunks = split_wav(speechy_wav(10))
    assert len(chunks) == 1
    assert chunks[0].offset_s == 0
    assert abs(chunks[0].duration_s - 10) < 1e-6


def test_long_clip_chunks_respect_cap_and_cover_audio():
    data = speechy_wav(75)
    chunks = split_wav(data, max_s=29.0)
    assert len(chunks) == 3
    assert all(c.duration_s <= 29.0 + 1e-6 for c in chunks)
    # contiguous and complete
    for a, b in zip(chunks, chunks[1:]):
        assert abs(a.offset_s + a.duration_s - b.offset_s) < 1e-3
    assert abs(chunks[-1].offset_s + chunks[-1].duration_s - 75) < 1e-3
    total = sum(len(read_wav(c.wav_bytes)[0]) for c in chunks)
    assert total == len(read_wav(data)[0])


def test_cut_lands_in_silence():
    chunks = split_wav(speechy_wav(40, gaps_every=4.0), max_s=29.0)
    cut = chunks[0].duration_s
    # gaps start at 24.0 and 28.0 s (0.3 s long); the cut must fall inside one
    assert any(g <= cut <= g + 0.3 for g in (24.0, 28.0))
