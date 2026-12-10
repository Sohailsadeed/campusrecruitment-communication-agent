import json

import numpy as np

from app.jam_v3.telemetry import RingBuffer, TelemetryEngine, encode, fuse, int16_to_float

SR = 16000


def test_ring_buffer_keeps_latest_in_order():
    rb = RingBuffer(1.0, SR)
    rb.push(np.arange(10000, dtype=np.float32))
    rb.push(np.arange(10000, 20000, dtype=np.float32))
    out = rb.latest()
    assert out.size == SR
    assert out[0] == 20000 - SR and out[-1] == 19999
    assert np.all(np.diff(out) == 1)


def test_engine_emits_every_hop_on_last_window():
    seen = []
    eng = TelemetryEngine(emotion=lambda a: (seen.append(a.size), {"confidence_score": 70})[1],
                          prosody=lambda a: {"stability_score": 90, "is_speaking": True})
    payloads = []
    frame = np.zeros(SR // 100, dtype=np.float32)  # 10 ms frames, like LiveKit
    for _ in range(1000):  # 10 s
        eng.push(frame)
        if eng.due():
            p = eng.compute()
            if p:
                payloads.append(p)
    assert len(payloads) == 4  # at 2.5, 5, 7.5, 10 s
    assert seen[0] == int(2.5 * SR) and seen[-1] == 5 * SR  # window grows then caps at 5 s
    last = payloads[-1]
    assert last["end_sec"] == 10.0 and last["start_sec"] == 5.0
    assert last["confidence"] == round(0.6 * 70 + 0.4 * 90, 1)


def test_analyzer_failure_falls_back_to_neutral():
    def boom(_):
        raise RuntimeError("model not loaded")

    eng = TelemetryEngine(emotion=boom, prosody=boom)
    eng.push(np.zeros(3 * SR, dtype=np.float32))
    p = eng.compute()
    assert p["confidence"] == round(0.6 * 50 + 0.4 * 85, 1)


def test_fuse_silence_uses_affect_only_and_payload_is_small():
    out = fuse({"confidence_score": 40}, {"is_speaking": False, "stability_score": 99})
    assert out["confidence"] == 40.0
    out.update(start_sec=0.0, end_sec=5.0, latency_ms=12.3, session_id=123456)
    data = encode(out)
    assert len(data) < 1024 and json.loads(data)["confidence"] == 40.0


def test_int16_conversion():
    x = int16_to_float(np.array([0, 16384, -32768], dtype=np.int16).tobytes())
    assert np.allclose(x, [0, 0.5, -1.0])
