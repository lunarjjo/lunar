"""Clip archive: every spoken line stored as a WAV file with a JSON sidecar.

The archive is self-describing: ``<id>.wav`` holds the exact synthesized
audio, ``<id>.json`` holds text, voice, language, speed, duration and RMS.
Kept small (newest ``keep`` clips) so it never grows without bound.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from . import dsp
from .wav import wav_bytes

CLIP_ID = re.compile(r"^[a-f0-9]{8}$")
DEFAULT_KEEP = 30


class ClipStore:
    """File-backed clip archive — one WAV + one JSON sidecar per clip."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)

    def save(
        self,
        text: str,
        audio: np.ndarray,
        sample_rate: int,
        *,
        voice: str = "",
        lang: str = "",
        speed: float = 1.0,
        keep: int = DEFAULT_KEEP,
    ) -> dict[str, Any] | None:
        """Write one clip + metadata; prune the archive down to ``keep`` clips."""
        a = np.asarray(audio, dtype=np.float32)
        if a.size == 0 or sample_rate <= 0:
            return None
        data = wav_bytes(a, sample_rate)
        meta: dict[str, Any] = {
            "id": "",
            "file": "",
            "text": " ".join(str(text).split())[:4000],
            "voice": str(voice)[:32],
            "lang": str(lang)[:8],
            "speed": round(float(speed), 2),
            "sample_rate": int(sample_rate),
            "duration_ms": int(len(a) / sample_rate * 1000),
            "bytes": len(data),
            "rms": dsp.chunk_rms(a),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "created_ts": round(time.time(), 3),
        }
        with self._lock:
            self._ensure()
            cid = uuid.uuid4().hex[:8]
            while (self.dir / f"{cid}.json").exists():
                cid = uuid.uuid4().hex[:8]
            meta["id"] = cid
            meta["file"] = f"{cid}.wav"
            (self.dir / meta["file"]).write_bytes(data)
            (self.dir / f"{cid}.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            self._prune_locked(keep)
        return meta

    def list(self) -> list[dict[str, Any]]:
        """Newest first. Corrupt sidecars are ignored, not fatal."""
        if not self.dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in self.dir.glob("*.json"):
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(meta, dict):
                continue
            cid = str(meta.get("id", ""))
            if CLIP_ID.match(cid) and (self.dir / f"{cid}.wav").exists():
                items.append(meta)
        items.sort(
            key=lambda m: (float(m.get("created_ts", 0.0)), str(m.get("id", ""))),
            reverse=True,
        )
        return items

    def get(self, clip_id: str) -> dict[str, Any] | None:
        if not CLIP_ID.match(str(clip_id)):
            return None
        meta_file = self.dir / f"{clip_id}.json"
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if isinstance(meta, dict) and meta.get("id") == clip_id and self.path(clip_id) is not None:
            return meta
        return None

    def path(self, clip_id: str) -> Path | None:
        if not CLIP_ID.match(str(clip_id)):
            return None
        wav = self.dir / f"{clip_id}.wav"
        return wav if wav.exists() else None

    def delete(self, clip_id: str) -> bool:
        if not CLIP_ID.match(str(clip_id)):
            return False
        removed = False
        with self._lock:
            for suffix in (".wav", ".json"):
                target = self.dir / f"{clip_id}{suffix}"
                try:
                    target.unlink()
                    removed = True
                except OSError:
                    pass
        return removed

    def _prune_locked(self, keep: int) -> None:
        try:
            keep = max(1, int(keep))
        except (TypeError, ValueError):
            keep = DEFAULT_KEEP
        for meta in self.list()[keep:]:
            for suffix in (".wav", ".json"):
                try:
                    (self.dir / f"{meta['id']}{suffix}").unlink()
                except OSError:
                    pass
