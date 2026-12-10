"""Typed contracts shared by JAM v3 stages. Times are seconds from the start of the clip."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    prob: Optional[float] = None

    def shifted(self, offset: float) -> "Word":
        return Word(self.text, round(self.start + offset, 3), round(self.end + offset, 3), self.prob)


@dataclass
class Transcript:
    text: str
    words: List[Word]
    provider: str
    model: str
    language: Optional[str] = None
    duration_s: Optional[float] = None
    cache_hit: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Transcript":
        d = dict(d)
        d["words"] = [Word(**w) for w in d.get("words", [])]
        return cls(**d)
