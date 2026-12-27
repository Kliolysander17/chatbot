"""Slow down password guessing. Kept in memory, so a restart clears it."""

import time

WINDOW_SECONDS = 15 * 60


class Attempts:
    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        start = time.monotonic() - WINDOW_SECONDS
        recent = [moment for moment in self._failures.get(key, []) if moment > start]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def blocked(self, key: str, limit: int) -> bool:
        return len(self._recent(key)) >= limit

    def fail(self, key: str) -> None:
        self._failures[key] = self._recent(key) + [time.monotonic()]

    def clear(self, key: str) -> None:
        self._failures.pop(key, None)
