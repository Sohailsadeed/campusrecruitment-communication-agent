"""Topic relevance by sentence-embedding similarity (no LLM, no System 1).

Embeds the JAM topic and the transcript with a sentence-embedding model (default
sentence-transformers/all-MiniLM-L6-v2, Apache-2.0, mean pooling) and scores their cosine similarity.
The same audio always gets the same score. Off-topic evals follow the mismatched-prompt method
(Malinin et al. 2016; Yoon et al. 2017): pair a response with another prompt and the score must drop.

Calibration (2026-12-11, provisional, 3 hand-written pairs): on-topic 0.57-0.87, mismatched -0.08-0.30.
REL_LOW/REL_HIGH map similarity to 0-100 and must be re-fit on ICNALE/S&I mismatched pairs.
Env: JAM_RELEVANCE_MODEL, JAM_RELEVANCE_LOW, JAM_RELEVANCE_HIGH.
Loaded with transformers directly: sentence_transformers pulls in sklearn, whose DLLs are blocked
by Application Control on the dev laptop.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

MODEL = os.getenv("JAM_RELEVANCE_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
REL_LOW = float(os.getenv("JAM_RELEVANCE_LOW", "0.25"))   # at or below: 0 (mismatched pairs sat <= 0.30)
REL_HIGH = float(os.getenv("JAM_RELEVANCE_HIGH", "0.55"))  # at or above: 100 (matched pairs sat >= 0.57)
CHUNK_S = 10.0

_TOK = _MOD = _DEV = None


def _load():
    global _TOK, _MOD, _DEV
    if _MOD is None:
        import torch
        from transformers import AutoModel, AutoTokenizer
        _DEV = "cuda" if torch.cuda.is_available() else "cpu"
        _TOK = AutoTokenizer.from_pretrained(MODEL)
        _MOD = AutoModel.from_pretrained(MODEL).to(_DEV).eval()
        logger.info("relevance model %s on %s", MODEL, _DEV)
    return _TOK, _MOD, _DEV


def embed(texts: List[str]):
    import torch
    tok, mod, dev = _load()
    b = tok(texts, padding=True, truncation=True, max_length=256, return_tensors="pt").to(dev)
    with torch.no_grad():
        h = mod(**b).last_hidden_state
    m = b["attention_mask"].unsqueeze(-1).float()
    return torch.nn.functional.normalize((h * m).sum(1) / m.sum(1), dim=-1)


def to_score(sim: float, low: float = REL_LOW, high: float = REL_HIGH) -> float:
    return round(100 * max(0.0, min(1.0, (sim - low) / max(high - low, 1e-6))), 1)


def chunks(words: Sequence[Any], span: float = CHUNK_S) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for w in words:
        if not out or w.start - out[-1]["start_s"] >= span:
            out.append({"start_s": round(w.start, 2), "end_s": round(w.end, 2), "text": w.text})
        else:
            out[-1]["text"] += " " + w.text
            out[-1]["end_s"] = round(w.end, 2)
    return out


def relevance(topic: str, transcript: str, words: Sequence[Any] = (), embed_fn=None) -> Optional[Dict[str, Any]]:
    """None when there is no topic or no speech (unmeasured), else score 0-100 plus per-chunk evidence."""
    topic, transcript = (topic or "").strip(), (transcript or "").strip()
    if not topic or not transcript:
        return None
    embed_fn = embed_fn or embed
    parts = chunks(words) if words else []
    E = embed_fn([topic, transcript] + [c["text"] for c in parts])
    sims = (E[1:] @ E[0]).tolist()
    sim = sims[0]
    for c, s in zip(parts, sims[1:]):
        c["similarity"] = round(s, 3)
        c["on_topic"] = s > REL_LOW
    return {"score": to_score(sim), "similarity": round(sim, 3), "model": MODEL,
            "on_topic_share": round(sum(c["on_topic"] for c in parts) / len(parts), 2) if parts else None,
            "chunks": parts}
