"""Verification and benchmark test script for Phase 1: audEERING Emotion Analysis Service.

Usage:
    docker exec speakflow-pre-websocket-backend-1 python test_emotion.py
    docker exec speakflow-pre-websocket-backend-1 python test_emotion.py --audio uploads/session_23.wav
"""

import argparse
import sys
import time
from pathlib import Path
import numpy as np

# Ensure app is in path
sys.path.insert(0, str(Path(__file__).parent))

from app.services.emotion import (
    load_model,
    analyze_audio_chunk,
    analyze_speech_emotion,
    buffer_emotion_point,
    drain_emotion_points,
    _get_device,
)


def run_benchmark(audio_path: str = None):
    print("=" * 65)
    print(" Phase 1: audEERING Emotion Analysis Service Benchmark")
    print("=" * 65)

    # 1. Device check
    device = _get_device()
    print(f"\n[1/4] Compute Device: {device}")

    # 2. Model Loading
    print("\n[2/4] Loading audEERING model...")
    t0 = time.perf_counter()
    model, processor = load_model()
    load_time_ms = (time.perf_counter() - t0) * 1000.0
    param_count = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"       Model Loaded in: {load_time_ms:.1f} ms")
    print(f"       Parameters:     {param_count:.1f}M")
    print(f"       Processor:      {type(processor).__name__}")

    # 3. Single-Chunk Inference Benchmark
    print("\n[3/4] Running Single-Chunk In-Memory Inference Benchmark...")
    if audio_path and Path(audio_path).exists():
        print(f"       Using Audio File: {audio_path}")
        sample_input = audio_path
    else:
        print("       Generating 1.5s Synthetic Speech Waveform (16kHz)...")
        # 1.5s simulated vocal signal: 180Hz fundamental with harmonics
        sr = 16000
        t = np.linspace(0, 1.5, int(1.5 * sr), endpoint=False)
        synthetic_wave = (
            0.5 * np.sin(2 * np.pi * 180 * t) +
            0.3 * np.sin(2 * np.pi * 360 * t) +
            0.2 * np.sin(2 * np.pi * 540 * t)
        ).astype(np.float32)
        sample_input = synthetic_wave

    # Warmup pass
    _ = analyze_audio_chunk(sample_input)

    # 5-iteration benchmark
    latencies = []
    chunk_result = None
    for i in range(5):
        res = analyze_audio_chunk(sample_input)
        latencies.append(res["latency_ms"])
        chunk_result = res

    avg_latency = np.mean(latencies)
    min_latency = np.min(latencies)
    print(f"       Avg Latency:    {avg_latency:.1f} ms  (Min: {min_latency:.1f} ms across 5 runs)")
    print(f"       Confidence:     {chunk_result['confidence_score']:.1f} / 100")
    print(f"       Nervousness:    {chunk_result['nervousness_score']:.1f} / 100")
    print(f"       Composure:      {chunk_result['composure_score']:.1f} / 100")
    print(f"       Delivery Style: {chunk_result['delivery_style']}")
    print(f"       PAD Scores:     Arousal={chunk_result['arousal']:.3f}, Valence={chunk_result['valence']:.3f}, Dominance={chunk_result['dominance']:.3f}")

    # 4. Full Turn / Timeline Evaluation
    print("\n[4/4] Testing Full Audio Analysis & Buffering...")
    test_wav = audio_path if (audio_path and Path(audio_path).exists()) else None
    if not test_wav:
        # Check if uploads directory has any sample
        uploads_dir = Path("uploads")
        if uploads_dir.exists():
            wav_files = list(uploads_dir.glob("*.wav"))
            if wav_files:
                test_wav = str(wav_files[0])

    if test_wav:
        print(f"       Analyzing Real Audio Session: {test_wav}")
        t0 = time.perf_counter()
        full_result = analyze_speech_emotion(test_wav)
        turn_ms = (time.perf_counter() - t0) * 1000.0
        summary = full_result["summary"]
        timeline = full_result["timeline"]
        print(f"       Total Duration Analyzed in: {turn_ms:.1f} ms")
        print(f"       Overall Confidence Score:   {summary['confidence_score']:.1f} / 100")
        print(f"       Overall Delivery Style:     {summary['delivery_style']}")
        print(f"       Timeline Points Extracted:  {len(timeline)}")
        if timeline:
            first_pt = timeline[0]
            print(f"       Sample Point (t={first_pt['start_sec']}s): Conf={first_pt['confidence']}, Nerv={first_pt['nervousness']}")
    else:
        print("       (No .wav files in uploads/ to run full timeline; synthetic chunk verified)")

    # Buffering test
    print("       Testing In-Memory / Redis Telemetry Buffering...")
    test_session_id = 99999
    buffer_emotion_point(test_session_id, {"confidence": 75.0, "nervousness": 25.0, "t_sec": 1.0})
    buffer_emotion_point(test_session_id, {"confidence": 80.0, "nervousness": 20.0, "t_sec": 2.0})
    drained = drain_emotion_points(test_session_id)
    assert len(drained) >= 2, f"Expected at least 2 points, got {len(drained)}"
    print(f"       Buffering Verified: Successfully drained {len(drained)} points for session {test_session_id}")

    print("\n" + "=" * 65)
    print(" PHASE 1 AUDIT RESULT: ALL SYSTEMS OPERATIONAL (PASS)")
    print("=" * 65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=str, default=None, help="Path to a test .wav or .webm file")
    args = parser.parse_args()
    run_benchmark(args.audio)

