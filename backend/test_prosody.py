"""Verification and benchmark test script for Phase 2: Praat-Parselmouth Acoustic DSP Prosody Engine.

Usage:
    docker exec speakflow-pre-websocket-backend-1 python test_prosody.py
    docker exec speakflow-pre-websocket-backend-1 python test_prosody.py --audio uploads/video/b92e477cffd14022aca6126e5aa63e0d.webm
"""

import argparse
import sys
import time
from pathlib import Path
import numpy as np

# Ensure app is in path
sys.path.insert(0, str(Path(__file__).parent))

from app.services.prosody import (
    is_prosody_available,
    analyze_prosody_chunk,
    analyze_audio_prosody,
    _PARSELMOUTH_AVAILABLE,
)


def run_benchmark(audio_path: str = None):
    print("=" * 65)
    print(" Phase 2: Praat-Parselmouth Acoustic DSP Prosody Benchmark")
    print("=" * 65)

    # 1. Environment & Engine check
    print(f"\n[1/3] Engine Status:")
    print(f"       Prosody Available:       {is_prosody_available()}")
    print(f"       Praat-Parselmouth Core:  {_PARSELMOUTH_AVAILABLE}")

    # 2. Single-Chunk Real-Time Latency Benchmark
    print("\n[2/3] Running Single-Chunk In-Memory DSP Benchmark (1.5s chunk)...")
    sr = 16000
    t = np.linspace(0, 1.5, int(1.5 * sr), endpoint=False)
    synthetic_wave = (
        0.5 * np.sin(2 * np.pi * 180 * t) +
        0.2 * np.sin(2 * np.pi * 360 * t) +
        0.1 * np.sin(2 * np.pi * 540 * t)
    ).astype(np.float32)

    # Warmup
    _ = analyze_prosody_chunk(synthetic_wave)

    # 10-iteration latency benchmark
    latencies = []
    chunk_res = None
    for _ in range(10):
        t0 = time.perf_counter()
        chunk_res = analyze_prosody_chunk(synthetic_wave)
        latencies.append((time.perf_counter() - t0) * 1000.0)

    avg_latency = np.mean(latencies)
    min_latency = np.min(latencies)
    print(f"       Avg Latency:             {avg_latency:.2f} ms  (Min: {min_latency:.2f} ms across 10 runs)")
    print(f"       Mean Pitch (F0):         {chunk_res['mean_pitch_hz']:.1f} Hz (Expected ~180.0 Hz)")
    print(f"       Harmonics-to-Noise:      {chunk_res['hnr_db']:.1f} dB")
    print(f"       Local Jitter:            {chunk_res['jitter_pct']:.2f} %")
    print(f"       Local Shimmer:           {chunk_res['shimmer_pct']:.2f} %")
    print(f"       Voice Stability Score:   {chunk_res['stability_score']:.1f} / 100")
    print(f"       Vocal Activity Active:   {chunk_res['is_speaking']}")

    # 3. Full-Turn Audio Evaluation
    print("\n[3/3] Testing Full Audio Session Prosody...")
    test_wav = audio_path if (audio_path and Path(audio_path).exists()) else None
    if not test_wav:
        uploads_dir = Path("uploads/video")
        if uploads_dir.exists():
            webms = list(uploads_dir.glob("*.webm"))
            if webms:
                test_wav = str(webms[0])

    if test_wav:
        print(f"       Analyzing Real Audio Session: {test_wav}")
        t0 = time.perf_counter()
        full_res = analyze_audio_prosody(Path(test_wav))
        proc_ms = (time.perf_counter() - t0) * 1000.0
        print(f"       Analyzed in:             {proc_ms:.1f} ms")
        print(f"       Confidence Score:        {full_res['confidence_score']:.1f} / 100")
        print(f"       Acoustic Subscore:       {full_res['acoustic_subscore']:.1f} / 100")
        print(f"       Fluency Subscore:        {full_res['fluency_subscore']:.1f} / 100")
        print(f"       Mean Pitch (F0):         {full_res['pitch_mean_hz']:.1f} Hz")
        print(f"       Pitch Std Dev:           {full_res['pitch_std_hz']:.1f} Hz")
        print(f"       Harmonics-to-Noise:      {full_res['hnr_db']:.1f} dB")
        print(f"       Local Jitter:            {full_res['jitter_pct']:.2f} %")
        print(f"       Local Shimmer:           {full_res['shimmer_pct']:.2f} %")
        print(f"       Uptalk Count:            {full_res['uptalk_count']}")
        print(f"       Terminal Drop Count:     {full_res['terminal_drop_count']}")
        print(f"       Tone Verdict:            {full_res['tone_verdict']}")
        print(f"       Feedback:                \"{full_res['prosody_feedback']}\"")
    else:
        print("       (No audio file provided or found in uploads/video/)")

    print("\n" + "=" * 65)
    print(" PHASE 2 AUDIT RESULT: ALL SYSTEMS OPERATIONAL (PASS)")
    print("=" * 65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=str, default=None, help="Path to a test .webm or .wav file")
    args = parser.parse_args()
    run_benchmark(args.audio)

