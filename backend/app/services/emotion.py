"""Speech emotion recognition using the official audEERING MSP-Podcast wav2vec2 continuous dimensional model.

Extracts Arousal, Dominance, and Valence (PAD dimensions) and calculates
calibrated real-time confidence, nervousness, and composure metrics.
"""

import io
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import torch
import torch.nn as nn
from transformers import Wav2Vec2Processor
from transformers.models.wav2vec2.modeling_wav2vec2 import (
    Wav2Vec2Model,
    Wav2Vec2PreTrainedModel,
)

from config import settings

logger = logging.getLogger(__name__)

MODEL_ID = "audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim"
TARGET_SAMPLE_RATE = 16000

_EMOTION_MODEL = None
_EMOTION_PROCESSOR = None
_DEVICE = None


class RegressionHead(nn.Module):
    """Fine-tuned audEERING MSP-Podcast regression classification head."""

    def __init__(self, config):
        super().__init__()
        self.dense = nn.Linear(config.hidden_size, config.hidden_size)
        self.dropout = nn.Dropout(config.final_dropout)
        self.out_proj = nn.Linear(config.hidden_size, config.num_labels)

    def forward(self, features, **kwargs):
        x = features
        x = self.dropout(x)
        x = self.dense(x)
        x = torch.tanh(x)
        x = self.dropout(x)
        return self.out_proj(x)


class EmotionModel(Wav2Vec2PreTrainedModel):
    """audEERING Speech Emotion Recognition Model with Wav2Vec2 backbone + RegressionHead."""

    def __init__(self, config):
        super().__init__(config)
        self.config = config
        self.wav2vec2 = Wav2Vec2Model(config)
        self.classifier = RegressionHead(config)
        self.init_weights()

    def forward(self, input_values):
        outputs = self.wav2vec2(input_values)
        hidden_states = outputs[0]
        # Average pooling over time dimension
        hidden_states = torch.mean(hidden_states, dim=1)
        logits = self.classifier(hidden_states)
        return hidden_states, logits


def _get_device() -> torch.device:
    global _DEVICE
    if _DEVICE is not None:
        return _DEVICE

    if torch.cuda.is_available():
        _DEVICE = torch.device("cuda")
        logger.info("audEERING Emotion Service using GPU: %s", torch.cuda.get_device_name(0))
    else:
        _DEVICE = torch.device("cpu")
        logger.info("audEERING Emotion Service using CPU")
    return _DEVICE


def _neutral_result() -> Dict[str, Any]:
    return {
        "summary": {
            "confidence_score": 50.0,
            "nervousness_score": 50.0,
            "composure_score": 60.0,
            "delivery_style": "Neutral",
            "peak_nervous_second": None,
        },
        "dimensions": {"arousal": 0.5, "valence": 0.5, "dominance": 0.5},
        "timeline": [],
    }


def load_model() -> Tuple[EmotionModel, Wav2Vec2Processor]:
    """Lazily load and cache the audEERING feature processor and fine-tuned EmotionModel."""
    global _EMOTION_MODEL, _EMOTION_PROCESSOR
    if _EMOTION_MODEL is not None and _EMOTION_PROCESSOR is not None:
        return _EMOTION_MODEL, _EMOTION_PROCESSOR

    device = _get_device()
    logger.info("Loading audEERING emotion model (%s) on %s...", MODEL_ID, device)
    start_t = time.perf_counter()

    processor = Wav2Vec2Processor.from_pretrained(MODEL_ID)
    model = EmotionModel.from_pretrained(MODEL_ID)
    model.to(device)
    model.eval()

    _EMOTION_MODEL = model
    _EMOTION_PROCESSOR = processor
    elapsed = (time.perf_counter() - start_t) * 1000.0
    logger.info("audEERING EmotionModel loaded successfully in %.1f ms", elapsed)
    return model, processor


def _resample(waveform: np.ndarray, sr: int, target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    if sr == target_sr or waveform.size == 0:
        return waveform.astype(np.float32, copy=False)

    try:
        import torchaudio.functional as AF
        tensor = torch.from_numpy(waveform.astype(np.float32))
        return AF.resample(tensor, sr, target_sr).numpy().astype(np.float32)
    except Exception:
        pass

    try:
        import librosa
        return librosa.resample(waveform.astype(np.float32), orig_sr=sr, target_sr=target_sr).astype(np.float32, copy=False)
    except Exception:
        pass

    duration = waveform.shape[0] / float(sr)
    target_len = max(1, int(round(duration * target_sr)))
    src_times = np.linspace(0.0, duration, num=waveform.shape[0], endpoint=False)
    dst_times = np.linspace(0.0, duration, num=target_len, endpoint=False)
    return np.interp(dst_times, src_times, waveform).astype(np.float32)


def _to_mono(waveform: np.ndarray) -> np.ndarray:
    if waveform.ndim > 1:
        if waveform.shape[0] <= 8 and waveform.shape[0] < waveform.shape[1]:
            waveform = waveform.mean(axis=0)
        else:
            waveform = waveform.mean(axis=1)
    return np.asarray(waveform, dtype=np.float32).reshape(-1)


def decode_audio_bytes(audio_bytes: bytes, target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """Decode raw audio bytes (WebM/Opus, WAV, OGG, PCM) in-memory without disk I/O."""
    if not audio_bytes:
        return np.array([], dtype=np.float32)

    # 1. Try PyAV container for WebM/Opus streaming chunks
    try:
        import av
        buf = io.BytesIO(audio_bytes)
        container = av.open(buf)
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=target_sr)
        frames: List[np.ndarray] = []
        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                frames.append(resampled.to_ndarray().reshape(-1))
        container.close()
        if frames:
            return np.concatenate(frames).astype(np.float32, copy=False)
    except Exception:
        pass

    # 2. Try soundfile (WAV, FLAC, OGG)
    try:
        import soundfile as sf
        buf = io.BytesIO(audio_bytes)
        data, sr = sf.read(buf, always_2d=False)
        return _resample(_to_mono(np.asarray(data)), int(sr), target_sr)
    except Exception:
        pass

    # 3. Fallback: treat as raw 16-bit 16kHz PCM
    if len(audio_bytes) % 2 == 0:
        try:
            pcm = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            return pcm
        except Exception:
            pass

    return np.array([], dtype=np.float32)


def _load_audio_file(audio_path: Union[str, Path], target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """Load an audio file from disk into a 16kHz mono float32 numpy array."""
    path = str(audio_path)
    if not os.path.exists(path):
        return np.array([], dtype=np.float32)

    try:
        with open(path, "rb") as f:
            raw_bytes = f.read()
        return decode_audio_bytes(raw_bytes, target_sr=target_sr)
    except Exception as exc:
        logger.warning("Failed to decode audio file %s: %s", path, exc)
        return np.array([], dtype=np.float32)


def calculate_metrics(arousal: float, valence: float, dominance: float) -> Tuple[float, float, float]:
    """Calculate Confidence, Nervousness, and Composure from continuous PAD scores."""
    confidence = np.clip(
        (dominance * 0.5 + valence * 0.3 + (1.0 - abs(arousal - 0.5)) * 0.2) * 100.0,
        0.0,
        100.0,
    )
    nervousness = np.clip(
        (arousal * 0.5 + (1.0 - dominance) * 0.3 + (1.0 - valence) * 0.2) * 100.0,
        0.0,
        100.0,
    )
    composure = np.clip(100.0 - (nervousness * 0.8), 0.0, 100.0)
    return float(confidence), float(nervousness), float(composure)


def classify_delivery_style(confidence: float, nervousness: float, composure: float) -> str:
    """Classify qualitative delivery style from metrics."""
    if nervousness >= 60.0:
        return "Hesitant"
    if confidence >= 70.0 and nervousness < 40.0:
        return "Confident & Authoritative"
    if composure >= 70.0:
        return "Calm & Composed"
    if confidence >= 55.0:
        return "Steady & Measured"
    return "Tentative"


def analyze_audio_chunk(audio_data: Union[bytes, np.ndarray, str, Path]) -> Dict[str, Any]:
    """In-memory, single-chunk emotion inference for real-time WebSocket telemetry."""
    start_t = time.perf_counter()

    if isinstance(audio_data, (str, Path)):
        waveform = _load_audio_file(audio_data)
    elif isinstance(audio_data, bytes):
        waveform = decode_audio_bytes(audio_data)
    elif isinstance(audio_data, np.ndarray):
        waveform = audio_data.astype(np.float32, copy=False)
    else:
        waveform = np.array([], dtype=np.float32)

    if waveform.size < int(0.2 * TARGET_SAMPLE_RATE):  # <200ms
        res = _neutral_result()["summary"]
        res.update({"arousal": 0.5, "valence": 0.5, "dominance": 0.5, "latency_ms": 0.0})
        return res

    try:
        model, processor = load_model()
        device = _get_device()

        # Run through Wav2Vec2Processor
        inputs = processor(waveform, sampling_rate=TARGET_SAMPLE_RATE)
        input_values = inputs["input_values"][0].reshape(1, -1)
        input_tensor = torch.from_numpy(input_values).to(device)

        with torch.no_grad():
            _, logits = model(input_tensor)

        vector = logits.detach().cpu().numpy().reshape(-1)[:3]
        if vector.size < 3:
            return _neutral_result()["summary"]

        # audEERING model output order: [0]=Arousal, [1]=Dominance, [2]=Valence
        arousal = float(np.clip(vector[0], 0.0, 1.0))
        dominance = float(np.clip(vector[1], 0.0, 1.0))
        valence = float(np.clip(vector[2], 0.0, 1.0))

        confidence, nervousness, composure = calculate_metrics(arousal, valence, dominance)
        delivery_style = classify_delivery_style(confidence, nervousness, composure)
        latency_ms = (time.perf_counter() - start_t) * 1000.0

        return {
            "confidence_score": round(confidence, 2),
            "nervousness_score": round(nervousness, 2),
            "composure_score": round(composure, 2),
            "delivery_style": delivery_style,
            "arousal": round(arousal, 4),
            "valence": round(valence, 4),
            "dominance": round(dominance, 4),
            "latency_ms": round(latency_ms, 2),
        }
    except Exception as exc:
        logger.warning("Single-chunk emotion inference failed: %s", exc)
        res = _neutral_result()["summary"]
        res.update({
            "arousal": 0.5,
            "valence": 0.5,
            "dominance": 0.5,
            "latency_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
        })
        return res


def analyze_speech_emotion(
    audio_path: Union[str, Path],
    chunk_duration_sec: float = 3.0,
    stride_sec: float = 1.5,
) -> Dict[str, Any]:
    """Full-turn offline speech emotion analysis with sliding window timeline."""
    try:
        waveform = _load_audio_file(audio_path)
        if waveform.size == 0:
            logger.warning("Emotion analysis received empty audio: %s", audio_path)
            return _neutral_result()

        model, processor = load_model()
        device = _get_device()

        chunk_size = max(1, int(round(chunk_duration_sec * TARGET_SAMPLE_RATE)))
        stride_size = max(1, int(round(stride_sec * TARGET_SAMPLE_RATE)))

        windows: List[Tuple[int, int]] = []
        total = waveform.shape[0]
        start = 0
        while start < total:
            end = min(start + chunk_size, total)
            windows.append((start, end))
            if end >= total:
                break
            start += stride_size

        timeline: List[Dict[str, Any]] = []
        nervous_values: List[float] = []
        dim_values: List[Tuple[float, float, float]] = []

        for start_idx, end_idx in windows:
            chunk = waveform[start_idx:end_idx]
            if chunk.size < int(0.2 * TARGET_SAMPLE_RATE):
                continue

            inputs = processor(chunk, sampling_rate=TARGET_SAMPLE_RATE)
            input_values = inputs["input_values"][0].reshape(1, -1)
            input_tensor = torch.from_numpy(input_values).to(device)

            with torch.no_grad():
                _, logits = model(input_tensor)

            vector = logits.detach().cpu().numpy().reshape(-1)[:3]
            if vector.size < 3:
                continue

            arousal = float(np.clip(vector[0], 0.0, 1.0))
            dominance = float(np.clip(vector[1], 0.0, 1.0))
            valence = float(np.clip(vector[2], 0.0, 1.0))
            dim_values.append((arousal, dominance, valence))

            conf, nerv, comp = calculate_metrics(arousal, valence, dominance)
            nervous_values.append(nerv)

            timeline.append({
                "start_sec": round(start_idx / TARGET_SAMPLE_RATE, 3),
                "end_sec": round(end_idx / TARGET_SAMPLE_RATE, 3),
                "confidence": round(conf, 2),
                "nervousness": round(nerv, 2),
                "composure": round(comp, 2),
                "arousal": round(arousal, 4),
                "valence": round(valence, 4),
                "dominance": round(dominance, 4),
            })

        if not dim_values:
            return _neutral_result()

        arr = np.array(dim_values)
        mean_arousal = float(arr[:, 0].mean())
        mean_dominance = float(arr[:, 1].mean())
        mean_valence = float(arr[:, 2].mean())

        confidence, nervousness, composure = calculate_metrics(mean_arousal, mean_valence, mean_dominance)
        peak_idx = int(np.argmax(nervous_values))
        peak_nervous_second: Optional[float] = timeline[peak_idx]["start_sec"] if timeline else None

        return {
            "summary": {
                "confidence_score": round(confidence, 2),
                "nervousness_score": round(nervousness, 2),
                "composure_score": round(composure, 2),
                "delivery_style": classify_delivery_style(confidence, nervousness, composure),
                "peak_nervous_second": peak_nervous_second,
            },
            "dimensions": {
                "arousal": round(mean_arousal, 4),
                "valence": round(mean_valence, 4),
                "dominance": round(mean_dominance, 4),
            },
            "timeline": timeline,
        }
    except Exception as exc:
        logger.warning("Speech emotion analysis failed for %s: %s", audio_path, exc)
        return _neutral_result()


# =====================================================================
# In-Memory & Redis Buffering for Live Multi-Chunk Telemetry
# =====================================================================

_LOCAL_BUFFERS: Dict[int, List[dict]] = {}
_REDIS_CLIENT = None
_REDIS_AVAILABLE: Optional[bool] = None
_REDIS_LAST_CHECK = 0.0
_REDIS_RECHECK_SECONDS = 30.0
_BUFFER_TTL_SECONDS = 3600
_MAX_LOCAL_POINTS = 5000


def _buffer_key(session_id: int) -> str:
    return f"emotion:session:{int(session_id)}"


def _get_redis():
    global _REDIS_CLIENT, _REDIS_AVAILABLE, _REDIS_LAST_CHECK
    now = time.monotonic()
    if _REDIS_AVAILABLE is True and _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    if _REDIS_AVAILABLE is False and (now - _REDIS_LAST_CHECK) < _REDIS_RECHECK_SECONDS:
        return None

    _REDIS_LAST_CHECK = now
    try:
        import redis
        redis_url = getattr(settings, "redis_url", None) or "redis://localhost:6379/0"
        client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        client.ping()
        _REDIS_CLIENT = client
        _REDIS_AVAILABLE = True
        return client
    except Exception:
        _REDIS_CLIENT = None
        _REDIS_AVAILABLE = False
        return None


def buffer_emotion_point(session_id: int, point: dict) -> None:
    """Buffer a real-time emotion telemetry point in Redis with in-memory fallback."""
    key = _buffer_key(session_id)
    client = _get_redis()
    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.rpush(key, json.dumps(point))
            pipe.expire(key, _BUFFER_TTL_SECONDS)
            pipe.execute()
            return
        except Exception:
            _REDIS_CLIENT = None
            _REDIS_AVAILABLE = False

    buffer = _LOCAL_BUFFERS.setdefault(int(session_id), [])
    buffer.append(point)
    if len(buffer) > _MAX_LOCAL_POINTS:
        del buffer[:-_MAX_LOCAL_POINTS]


def drain_emotion_points(session_id: int) -> List[dict]:
    """Drain all accumulated real-time emotion points for a completed session."""
    points: List[dict] = []
    key = _buffer_key(session_id)
    client = _get_redis()
    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.lrange(key, 0, -1)
            pipe.delete(key)
            raw_points, _ = pipe.execute()
            for raw in raw_points or []:
                try:
                    points.append(json.loads(raw))
                except Exception:
                    continue
        except Exception:
            _REDIS_CLIENT = None
            _REDIS_AVAILABLE = False

    points.extend(_LOCAL_BUFFERS.pop(int(session_id), []))
    return points
