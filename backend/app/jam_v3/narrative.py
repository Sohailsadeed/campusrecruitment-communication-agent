"""LLM narrative over the scored session (Groq in dev, Ollama in prod) with a strict JSON shape."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

SYSTEM = (
    "You are a campus-placement speaking coach scoring a 1-minute JAM (Just A Minute) talk. "
    "Use only the numbers and transcript given. Be specific and kind. Return JSON only with keys: "
    "summary (2 sentences), strengths (list of 2), improvements (list of 3, each {dimension, issue, drill}), "
    "content_score (0-100: on-topic, coherent, clear claim), topic_adherence (0-100), "
    "rewrites (list of up to 3 weakest sentences, each {quote, better, tip}: quote copied word for word "
    "from the transcript, better = the same idea said more clearly in at most 30 words, "
    "tip = one plain-English tip in at most 15 words a college student understands)."
    " The app hears audio only: never suggest eye contact, posture, gestures or facial expressions."
)


def build_prompt(topic: str, transcript: str, session: Dict[str, Any], scores: Dict[str, Any],
                 worst_windows: List[Dict[str, Any]]) -> str:
    return json.dumps({
        "topic": topic or "unknown",
        "transcript": transcript[:4000],
        "metrics": {k: session[k] for k in ("duration_s", "wpm", "filler_count", "repeats", "freezes",
                                            "longest_pause_s", "start_latency_s", "mattr")},
        "dimension_scores": scores["dimensions"],
        "weakest_moments": worst_windows[:4],
    }, ensure_ascii=False)


def validate(d: Dict[str, Any]) -> Dict[str, Any]:
    imp = [i for i in d.get("improvements", []) if isinstance(i, dict)][:3]
    return {
        "summary": str(d.get("summary", "")).strip(),
        "strengths": [str(s) for s in d.get("strengths", [])][:3],
        "improvements": [{"dimension": str(i.get("dimension", "")), "issue": str(i.get("issue", "")),
                          "drill": str(i.get("drill", ""))} for i in imp],
        "content_score": max(0, min(100, int(float(d.get("content_score", 0) or 0)))),
        "topic_adherence": max(0, min(100, int(float(d.get("topic_adherence", 0) or 0)))),
        "rewrites": [{"quote": str(r.get("quote", "")).strip(), "better": str(r.get("better", "")).strip(),
                      "tip": str(r.get("tip", "")).strip()}
                     for r in d.get("rewrites", []) or [] if isinstance(r, dict)
                     and str(r.get("quote", "")).strip() and str(r.get("better", "")).strip()][:3],
    }


def _toks(s: str) -> List[str]:
    return [t for t in re.sub(r"[^a-z0-9' ]", " ", s.lower()).split() if t]


def locate(quote: str, words: Sequence[Any]) -> Optional[float]:
    """Start time (s) of the first 3 words of ``quote`` in the word list, or None if it isn't there."""
    q = _toks(quote)[:3]
    if not q:
        return None
    toks = [(_toks(getattr(w, "text", "")) or [""])[0] for w in words]
    for i in range(len(toks) - len(q) + 1):
        if toks[i:i + len(q)] == q:
            return round(float(words[i].start), 2)
    return None


def generate(llm, topic: str, transcript: str, session: Dict[str, Any], scores: Dict[str, Any],
             worst_windows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = validate(llm.complete_json(SYSTEM, build_prompt(topic, transcript, session, scores, worst_windows)))
    # Keep only rewrites that quote what the student actually said (the model sometimes invents one).
    said = " " + " ".join(_toks(transcript)) + " "
    out["rewrites"] = [r for r in out["rewrites"] if " " + " ".join(_toks(r["quote"])[:3]) + " " in said]
    return out
