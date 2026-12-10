"""LLM narrative over the scored session (Groq in dev, Ollama in prod) with a strict JSON shape."""
from __future__ import annotations

import json
from typing import Any, Dict, List

SYSTEM = (
    "You are a campus-placement speaking coach scoring a 1-minute JAM (Just A Minute) talk. "
    "Use only the numbers and transcript given. Be specific and kind. Return JSON only with keys: "
    "summary (2 sentences), strengths (list of 2), improvements (list of 3, each {dimension, issue, drill}), "
    "content_score (0-100: on-topic, coherent, clear claim), topic_adherence (0-100)."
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
    }


def generate(llm, topic: str, transcript: str, session: Dict[str, Any], scores: Dict[str, Any],
             worst_windows: List[Dict[str, Any]]) -> Dict[str, Any]:
    return validate(llm.complete_json(SYSTEM, build_prompt(topic, transcript, session, scores, worst_windows)))
