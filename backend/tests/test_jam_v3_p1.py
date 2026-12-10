"""P1 slice: windowing, code metrics, scorer, narrative validation, and the pipeline with fakes."""
import shutil
from pathlib import Path

import pytest

from app.jam_v3 import narrative, scorer
from app.jam_v3.contracts import Transcript, Word
from app.jam_v3.windows import (
    count_fillers, count_repeats, make_windows, mattr, pauses_between, session_metrics, window_metrics,
)


def W(t, s, e):
    return Word(t, s, e)


WORDS = [W("So", 0.5, 0.7), W("um", 0.8, 1.0), W("I", 1.1, 1.2), W("I", 1.25, 1.35), W("think", 1.4, 1.7),
         W("you", 1.8, 1.9), W("know", 1.95, 2.1), W("technology", 4.0, 4.6), W("helps", 4.7, 5.0),
         W("students", 5.1, 5.6), W("learn", 5.7, 6.0), W("uh", 6.9, 7.1), W("faster", 7.2, 7.6)]


def test_windows_cover_duration_with_hop():
    assert make_windows(12.0) == [(0.0, 5.0), (2.5, 7.5), (5.0, 10.0), (7.5, 12.0)]
    assert make_windows(3.0) == [(0.0, 3.0)]
    assert make_windows(0) == []


def test_fillers_repeats_pauses():
    assert count_fillers(WORDS) == {"um": 1, "uh": 1, "you know": 1}
    assert count_repeats(WORDS) == 1
    ps = pauses_between(WORDS)
    assert max(p.dur for p in ps) == pytest.approx(1.9)
    assert 0 < mattr(WORDS) <= 1


def test_session_and_window_metrics():
    s = session_metrics(WORDS, 8.0)
    assert s["n_words"] == 13 and s["filler_count"] == 3 and s["freezes"] == 1
    assert s["start_latency_s"] == 0.5 and s["wpm"] > 0
    ws = window_metrics(WORDS, 8.0)
    assert [w.idx for w in ws] == [0, 1, 2]
    assert ws[0].freezes == 1 and ws[0].fillers == 2


def test_scorer_bounds_and_evidence():
    s = session_metrics(WORDS, 8.0)
    ws = window_metrics(WORDS, 8.0)
    affect = [{"idx": w.idx, "is_speaking": True, "stability_score": 80, "mean_pitch_hz": 150 + 20 * w.idx,
               "confidence_score": 60} for w in ws]
    out = scorer.score(s, ws, affect)
    assert set(out["dimensions"]) == set(scorer.DIMENSIONS)
    assert all(0 <= v <= 100 for v in out["dimensions"].values())
    assert out["evidence"]["pausing"][0] == 0  # the 1.9 s freeze sits in window 0
    assert out["weakest"] in scorer.DIMENSIONS
    assert scorer.score(s, ws, affect, content={"score": 90})["dimensions"]["content"] == 90


def test_legacy_score_matches_v2_rules():
    out = scorer.legacy_score(session_metrics(WORDS, 8.0))
    assert 0 <= out["score"] <= 100 and out["infractions"]


def test_narrative_validate_clamps_and_trims():
    d = narrative.validate({"summary": " ok ", "strengths": ["a", "b", "c", "d"],
                            "improvements": [{"dimension": "pace", "issue": "x", "drill": "y"}, "bad"],
                            "content_score": 140, "topic_adherence": "55"})
    assert d["summary"] == "ok" and len(d["strengths"]) == 3 and len(d["improvements"]) == 1
    assert d["content_score"] == 100 and d["topic_adherence"] == 55


class FakeSTT:
    def transcribe(self, wav_path, *, keyterms=None):
        return Transcript(text=" ".join(w.text for w in WORDS), words=list(WORDS), provider="fake", model="fake")


class FakeLLM:
    def __init__(self, fail=False):
        self.fail = fail

    def complete_json(self, system, user):
        if self.fail:
            raise RuntimeError("llm down")
        assert '"dimension_scores"' in user
        return {"summary": "Good start.", "strengths": ["clear claim"], "improvements": [], "content_score": 72,
                "topic_adherence": 80,
                "rewrites": [{"quote": TRANSCRIPT_HEAD, "better": "Clearer.", "tip": "Lead with the point."},
                             {"quote": "words nobody said", "better": "x", "tip": "y"}]}


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
@pytest.mark.parametrize("fail_llm", [False, True])
def test_pipeline_runs_and_degrades(tmp_path: Path, fail_llm):
    from app.jam_v3 import pipeline
    from tests.audio_utils import speechy_wav

    src = tmp_path / "in.wav"
    src.write_bytes(speechy_wav(8.0))

    class S:
        llm_provider = "fake"

    seen = []
    rep = pipeline.run(src, topic="AI in education", settings=S(), stt=FakeSTT(), llm=FakeLLM(fail_llm),
                       on_progress=lambda p: seen.append((p["stage"], sorted(p["dimensions"]))),
                       analyze_prosody=lambda x: {"is_speaking": True, "stability_score": 85, "mean_pitch_hz": 160},
                       analyze_emotion=lambda x: {"confidence_score": 70, "arousal": 0.5}, workdir=tmp_path)
    assert rep["audio"]["duration_s"] == pytest.approx(8.0, abs=0.05)
    assert len(rep["windows"]) == 3 and rep["windows"][0]["affect"]["confidence_score"] == 70
    if fail_llm:
        assert rep["narrative"] is None and rep["stages"]["narrative"].startswith("unavailable")
    else:
        assert rep["scores"]["dimensions"]["content"] == 72 and rep["stages"]["narrative"] == "ok (fake)"
        rw = rep["narrative"]["rewrites"]
        assert len(rw) == 1 and rw[0]["start_s"] == WORDS[0].start  # invented quote dropped
    assert seen[0] == ("speech", ["fluency", "pace", "pausing"])
    assert seen[1] == ("voice", ["confidence", "fluency", "pace", "pausing", "prosody"])


TRANSCRIPT_HEAD = " ".join(w.text for w in WORDS[:4])


def test_narrative_rewrites_validate_and_locate():
    d = narrative.validate({"rewrites": [{"quote": " a b ", "better": "c", "tip": "t"}, {"quote": "", "better": "x"},
                                         "bad", {"quote": "q", "better": "b"}, {"quote": "q2", "better": "b2"}]})
    assert [r["quote"] for r in d["rewrites"]] == ["a b", "q", "q2"]
    assert narrative.locate(TRANSCRIPT_HEAD, WORDS) == WORDS[0].start
    assert narrative.locate("not in it", WORDS) is None


def test_progress_file_roundtrip(tmp_path: Path):
    from app.jam_v3 import persist

    p = persist.progress_path(42, tmp_path)
    p.parent.mkdir(parents=True)
    persist.write_progress(p, {"stage": "speech", "dimensions": {"pace": 80.0}, "done": False})
    assert persist.read_progress(42, tmp_path)["dimensions"] == {"pace": 80.0}
    assert persist.read_progress(43, tmp_path) is None


def test_stutter_events_shown_and_lower_fluency():
    from app.jam_v3.windows import stutter_events
    ev = stutter_events(WORDS)
    assert len(ev) == count_repeats(WORDS) and ev[0]["type"] == "word_repetition"
    s = session_metrics(WORDS, 600.0)
    assert s["stutter_count"] == len(ev) and s["stutter_events"] == ev
    base = scorer.score(dict(s, stutter_count=0), window_metrics(WORDS, 600.0), [])["dimensions"]["fluency"]
    hit = scorer.score(s, window_metrics(WORDS, 600.0), [])["dimensions"]["fluency"]
    assert hit < base


def test_unmeasured_affect_is_null_not_50():
    s = session_metrics(WORDS, 600.0)
    ws = window_metrics(WORDS, 600.0)
    out = scorer.score(s, ws, [])
    assert out["dimensions"]["prosody"] is None and out["dimensions"]["confidence"] is None
    assert out["unmeasured"] == ["confidence", "prosody"] and out["weakest"] not in out["unmeasured"]
    d = out["dimensions"]
    exp = (0.2 * d["fluency"] + 0.15 * d["pace"] + 0.15 * d["pausing"] + 0.2 * d["content"]) / 0.7
    assert abs(out["overall"] - round(exp, 1)) <= 0.1
    # emotion model missing (prosody only): confidence stays null, prosody is scored
    aff = [{"idx": w.idx, "is_speaking": True, "stability_score": 80, "mean_pitch_hz": 150} for w in ws]
    out2 = scorer.score(s, ws, aff)
    assert out2["dimensions"]["prosody"] is not None and out2["dimensions"]["confidence"] is None
