"""Stream automation: timed announcements and persona presets.

Pure logic with an injectable clock so tests never sleep.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

# Config keys that belong to a "persona" — what a preset saves and restores.
PERSONA_KEYS: tuple[str, ...] = (
    "voice",
    "voice_blend_enabled",
    "voice_blend_b",
    "voice_blend_ratio",
    "eq_preset",
    "lang",
    "speed",
    "sentence_pause",
    "clause_pause",
)

_PERSONA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,23}$")
ANNOUNCEMENT_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{3,23}$")
MAX_ANNOUNCEMENTS = 16
MAX_PERSONAS = 20
MIN_INTERVAL_MIN = 1
MAX_INTERVAL_MIN = 1440


def valid_persona_name(name: str) -> str:
    """Return the cleaned preset name, or "" when the name is not allowed."""
    name = str(name).strip()
    return name if _PERSONA_NAME.match(name) else ""


class AnnouncementScheduler:
    """Decide which announcements fire now.

    An announcement is armed on first sight and fires one interval later,
    then once per interval. Missed slots never burst: a late tick fires once
    and restarts the countdown from *now*.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._next: dict[str, float] = {}

    def reset(self) -> None:
        self._next.clear()

    def pending(self) -> dict[str, float]:
        """Copy of armed deadlines (for status/tests)."""
        return dict(self._next)

    def due(
        self,
        announcements: list[dict[str, Any]],
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Return announcements whose timer expired; advance their deadlines."""
        now = self._clock() if now is None else now
        active: set[str] = set()
        fired: list[dict[str, Any]] = []
        for item in announcements:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("id", ""))
            if not aid:
                continue
            active.add(aid)
            if not item.get("enabled"):
                self._next.pop(aid, None)
                continue
            try:
                interval_min = int(item.get("interval_min", 15))
            except (TypeError, ValueError):
                interval_min = 15
            interval_min = min(max(interval_min, MIN_INTERVAL_MIN), MAX_INTERVAL_MIN)
            interval = interval_min * 60.0
            deadline = self._next.get(aid)
            if deadline is None:
                # First sight: arm the timer, never fire at boot.
                self._next[aid] = now + interval
                continue
            if now >= deadline:
                fired.append(item)
                self._next[aid] = now + interval
        for stale in [key for key in self._next if key not in active]:
            self._next.pop(stale, None)
        return fired
