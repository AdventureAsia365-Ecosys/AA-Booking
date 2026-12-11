"""Fixed one-minute rate windows in memory, per key (AA-1389 for the workqueue counts route; AA-1411 shares it with
the DMC answer link). Per process (per ECS task): the effective limit is the value times the running tasks."""

from __future__ import annotations

import time
from typing import Any


class MinuteWindow:
    """Fixed one-minute windows per key, in memory (bounded: cleared when it grows past ``max_keys``)."""

    def __init__(self, max_keys: int = 10_000, clock: Any = time.time) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._max = max_keys
        self._clock = clock

    def hit(self, key: str, limit: int) -> int | None:
        """None when allowed (counted), else the seconds until the window ends (Retry-After)."""
        return self.hit_all([(key, limit)])

    def hit_all(self, limits: list[tuple[str, int]]) -> int | None:
        """Every window checked first, then all counted: None when all allow, else the seconds until the minute ends
        and NO window counted (a refused request uses no slot anywhere)."""
        now = self._clock()
        minute = int(now // 60)
        current: dict[str, int] = {}
        for key, limit in limits:
            window, count = self._counts.get(key, (minute, 0))
            current[key] = count if window == minute else 0
            if current[key] >= limit:
                return max(1, 60 - int(now) % 60)
        if len(self._counts) + len(limits) > self._max:
            self._counts.clear()
        for key, _limit in limits:
            self._counts[key] = (minute, current[key] + 1)
        return None

    def counting(self, key: str) -> bool:
        """True when ``key`` already has a window in the current minute (it was counted this minute)."""
        found = self._counts.get(key)
        return found is not None and found[0] == int(self._clock() // 60)

    def clear(self) -> None:
        self._counts.clear()
