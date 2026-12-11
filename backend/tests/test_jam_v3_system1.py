import numpy as np

from app.jam_v3.contracts import Transcript
from app.jam_v3.system1 import NUDGES, SR, System1Coach, classify, count_fillers, longest_pause


class FakeSTT:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def transcribe(self, path, keyterms=None):
        self.calls += 1
        return Transcript(text=self.text, words=[], provider="fake", model="fake")


class FakeLLM:
    def __init__(self, out=None, fail=False):
        self.out, self.fail = out or {}, fail

    def complete_json(self, system, user):
        if self.fail:
            raise RuntimeError("down")
        return self.out


def tone(seconds=5.0):
    t = np.arange(int(seconds * SR)) / SR
    return (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_count_fillers():
    assert count_fillers("Um so I think, uh, you know it is good") == 3
    assert count_fillers("I like dogs") == 0


def test_classify_priorities():
    assert classify(1, 5, 0, {}) == "keep_talking"
    assert classify(12, 5, 0, {}) == "on_track"  # 144 wpm
    assert classify(6, 5, 0, {}) == "speed_up"  # 72 wpm
    assert classify(17, 5, 0, {}) == "slow_down"  # 204 wpm
    assert classify(12, 5, 3, {}) == "fewer_fillers"
    assert classify(16, 5, 3, {"nervousness": 80}) == "steady"  # 192 wpm + nervous


def test_window_buffering():
    c = System1Coach(stt=FakeSTT("x"), llm=None)
    c.push(tone(3))
    assert not c.due()
    c.push(tone(2.5))
    assert c.due()
    audio, start = c.take()
    assert start == 0.0 and audio.size == int(5.5 * SR)
    assert not c.due()
    _, start2 = c.take()
    assert start2 == 5.5


def test_step_rules_only_when_llm_down():
    text = "um so I think uh social media helps students learn faster today"
    c = System1Coach(stt=FakeSTT(text), llm=FakeLLM(fail=True), topic="Social media")
    out = c.step(tone(), 0.0, {"nervousness": 40})
    assert out["state"] == "fewer_fillers" and out["nudge"] == NUDGES["fewer_fillers"]
    assert out["words"] == 12 and out["fillers"] == 2 and out["end_sec"] == 5.0


def test_step_never_judges_topic():
    # Topic relevance moved to embedding similarity after the session; an LLM "off topic" is ignored live.
    llm = FakeLLM({"on_topic": False, "nudge": "Link this back to students."})
    c = System1Coach(stt=FakeSTT("the weather in my city has been very sunny lately"), llm=llm, topic="Social media")
    out = c.step(tone(), 5.0)
    assert out["state"] != "back_to_topic" and "on_topic" not in out
    assert "back_to_topic" not in NUDGES


def test_silence_skips_stt():
    stt = FakeSTT("hello")
    c = System1Coach(stt=stt, llm=FakeLLM({"nudge": "x"}))
    out = c.step(np.zeros(5 * SR, np.float32), 0.0)
    assert stt.calls == 0 and out["state"] == "keep_talking"


def test_payload_fits_data_packet():
    from app.jam_v3.telemetry import encode

    c = System1Coach(stt=FakeSTT("word " * 40), llm=FakeLLM({"nudge": "y " * 30}))
    assert len(encode(c.step(tone(), 0.0))) < 1024


def test_classify_scales_with_window():
    assert classify(4, 10, 0, {}) == "keep_talking"  # 0.4 words/s
    assert classify(24, 10, 0, {}) == "on_track"  # 144 wpm
    assert classify(24, 10, 2, {}) == "fewer_fillers"  # 12/min
    assert classify(24, 10, 1, {}) == "on_track"  # 6/min


def test_sliding_window_uses_last_10s_and_one_stt_per_hop():
    stt = FakeSTT("one two three four five six seven eight nine ten eleven twelve")
    c = System1Coach(stt=stt, llm=None, window_s=10, hop_s=5)
    first = c.step(tone(), 0.0)
    assert first["start_sec"] == 0.0 and first["end_sec"] == 5.0 and first["words"] == 12
    second = c.step(tone(), 5.0)
    assert second["start_sec"] == 0.0 and second["end_sec"] == 10.0 and second["words"] == 24
    assert second["wpm"] == 144 and second["state"] == "on_track"
    third = c.step(tone(), 10.0)
    assert third["start_sec"] == 5.0 and third["end_sec"] == 15.0 and third["words"] == 24
    assert stt.calls == 3  # each hop is transcribed once, never re-billed


def test_hop_drives_due():
    c = System1Coach(stt=FakeSTT("x"), llm=None, window_s=10, hop_s=5)
    c.push(tone(5))
    assert c.due()


def test_nudge_must_match_state():
    from app.jam_v3.system1 import nudge_fits
    assert not nudge_fits("speed_up", "Slow down, breathe, keep steady pace.")
    assert nudge_fits("speed_up", "Pick up the pace a little.")
    assert not nudge_fits("on_track", "Finish strong, keep eye contact.")
    assert nudge_fits("on_track", "Good flow. Keep going.")
    assert not nudge_fits("fewer_fillers", "Focus on your main point now.")


def test_live_like_and_repeats():
    from app.jam_v3.system1 import count_fillers, count_repeats
    assert count_fillers("it was like so big") == 1
    assert count_fillers("I like dogs and would like cats") == 0
    assert count_repeats("I I went to the the shop") == 2


def test_longest_pause_finds_mid_speech_gap():
    a = np.concatenate([tone(1.5), np.zeros(int(2.5 * SR), np.float32), tone(1.0)])
    assert 2.3 <= longest_pause(a) <= 2.6
    assert longest_pause(tone(5.0)) == 0.0


def test_mid_speech_pause_forces_keep_talking():
    text = "social media helps students share notes and find study groups quickly"
    gap = np.concatenate([tone(1.5), np.zeros(int(2.5 * SR), np.float32), tone(1.0)])
    out = System1Coach(stt=FakeSTT(text), llm=FakeLLM(fail=True)).step(gap, 0.0)
    assert out["state"] == "keep_talking" and out["pause_s"] >= 2.0
    assert out["nudge"] == NUDGES["keep_talking"]
    short = np.concatenate([tone(2.0), np.zeros(int(1.0 * SR), np.float32), tone(2.0)])
    out = System1Coach(stt=FakeSTT(text), llm=FakeLLM(fail=True)).step(short, 0.0)
    assert out["state"] != "keep_talking"
