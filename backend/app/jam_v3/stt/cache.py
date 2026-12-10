"""Transcript cache keyed by sha256(audio bytes) + provider settings. File-backed, one JSON per key."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Optional

from app.jam_v3.contracts import Transcript


def audio_key(data: bytes, *parts: str) -> str:
    h = hashlib.sha256(data)
    for p in parts:
        h.update(b"\x00" + p.encode())
    return h.hexdigest()


class TranscriptCache:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Optional[Transcript]:
        p = self._path(key)
        if not p.exists():
            return None
        try:
            t = Transcript.from_dict(json.loads(p.read_text("utf-8")))
        except (ValueError, TypeError, KeyError):
            return None
        t.cache_hit = True
        return t

    def put(self, key: str, t: Transcript) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        d = t.to_dict()
        d["cache_hit"] = False
        fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, p)  # atomic: concurrent workers never read half a file
