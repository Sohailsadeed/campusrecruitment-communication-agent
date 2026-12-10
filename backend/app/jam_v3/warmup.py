"""Load the audEERING emotion model (and Parselmouth) before the first job, so the first
student doesn't wait ~10 s for weights + CUDA init. Never raises: a failed warm-up just
means the first job loads lazily as before."""
from __future__ import annotations

import logging
import time

import numpy as np

logger = logging.getLogger(__name__)


def warm_models() -> float:
    t = time.perf_counter()
    try:
        from app.services.emotion import analyze_audio_chunk, load_model
        from app.services.prosody import analyze_prosody_chunk

        load_model()
        clip = (0.05 * np.random.default_rng(0).standard_normal(32000)).astype(np.float32)  # 2 s at 16 kHz
        analyze_audio_chunk(clip)  # first inference compiles CUDA kernels
        analyze_prosody_chunk(clip)
    except Exception:  # noqa: BLE001
        logger.exception("JAM v3 warm-up failed; models will load on first job")
    dt = time.perf_counter() - t
    logger.info("JAM v3 models warm in %.1f s", dt)
    return dt
