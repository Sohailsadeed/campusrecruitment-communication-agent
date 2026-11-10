"""Verification and benchmark test script for Phase 3: WebSocket Live Telemetry Gateway.

Tests end-to-end full-duplex WebSocket connection, binary audio streaming,
real-time JSON telemetry dispatch, and buffered REST retrieval.

Usage:
    docker exec speakflow-pre-websocket-backend-1 python test_ws_telemetry.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path
import numpy as np

# Ensure app is in path
sys.path.insert(0, str(Path(__file__).parent))


async def test_websocket_stream(uri: str, session_id: int = 88888):
    import websockets

    print(f"\n[Connecting] Opening WebSocket at {uri}...")
    async with websockets.connect(uri) as ws:
        print(" Connected successfully.")

        # 1. Test ping/pong text message
        print("\n[Step 1] Testing Text Ping/Pong...")
        await ws.send("ping")
        pong_resp = await asyncio.wait_for(ws.recv(), timeout=2.0)
        pong_data = json.loads(pong_resp)
        assert pong_data.get("type") == "pong", f"Expected pong, got {pong_resp}"
        print(f" Ping/Pong Verified: {pong_data}")

        # 2. Test Binary Streaming (3 successive 1.5s audio chunks)
        print("\n[Step 2] Streaming 3 Real-Time Audio Chunks (1.5s each @ 16kHz)...")
        sr = 16000
        t = np.linspace(0, 1.5, int(1.5 * sr), endpoint=False)
        synthetic_wave = (
            0.5 * np.sin(2 * np.pi * 180 * t) +
            0.2 * np.sin(2 * np.pi * 360 * t)
        ).astype(np.float32)
        # Convert to 16-bit PCM bytes
        pcm_bytes = (synthetic_wave * 32767.0).astype(np.int16).tobytes()

        latencies = []
        last_frame = None

        for chunk_idx in range(1, 4):
            t_start = time.perf_counter()
            await ws.send(pcm_bytes)
            raw_response = await asyncio.wait_for(ws.recv(), timeout=5.0)
            round_trip_ms = (time.perf_counter() - t_start) * 1000.0
            latencies.append(round_trip_ms)

            telemetry = json.loads(raw_response)
            last_frame = telemetry
            print(f"   Chunk #{chunk_idx} -> Round-trip: {round_trip_ms:.1f}ms (Server Latency: {telemetry.get('latency_ms')}ms)")
            print(f"               Live Confidence Needle: {telemetry.get('confidence')}% | Tone: {telemetry.get('delivery_style')}")
            print(f"               PAD: A={telemetry.get('arousal')}, V={telemetry.get('valence')}, D={telemetry.get('dominance')}")
            print(f"               DSP: Pitch={telemetry.get('pitch_hz')}Hz, HNR={telemetry.get('hnr_db')}dB, Jitter={telemetry.get('jitter_pct')}%, Shimmer={telemetry.get('shimmer_pct')}%")

        avg_rtt = np.mean(latencies)
        print(f"\n   Average Full-Duplex Round-Trip Latency: {avg_rtt:.1f} ms")

        # 3. Clean Disconnect
        print("\n[Step 3] Sending 'close' command for graceful termination...")
        await ws.send("close")

    print(" WebSocket closed gracefully.")
    return last_frame


def verify_rest_buffer(session_id: int = 88888):
    import requests
    print(f"\n[Step 4] Verifying Buffered Telemetry via REST: GET /api/session/{session_id}/emotion...")
    resp = requests.get(f"http://localhost:8000/api/session/{session_id}/emotion", timeout=5)
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
    data = resp.json()
    print(f"   Status:            {data.get('status')}")
    print(f"   Points Accumulated: {data.get('points_count')}")
    print(f"   Buffered Summary:  {data.get('summary')}")
    assert data.get("points_count", 0) >= 3, f"Expected at least 3 points, got {data.get('points_count')}"
    print(" REST Buffer Retrieval Verified!")


async def main():
    print("=" * 65)
    print(" Phase 3: WebSocket Live Telemetry Gateway Benchmark")
    print("=" * 65)

    test_session = 88888

    # Test primary endpoint
    uri_primary = f"ws://localhost:8000/ws/session/{test_session}/emotion"
    await test_websocket_stream(uri_primary, test_session)

    # Test alias endpoint
    uri_alias = f"ws://localhost:8000/ws/telemetry/{test_session + 1}"
    await test_websocket_stream(uri_alias, test_session + 1)

    # Test REST buffer
    verify_rest_buffer(test_session)

    print("\n" + "=" * 65)
    print(" PHASE 3 AUDIT RESULT: ALL SYSTEMS OPERATIONAL (PASS)")
    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(main())

