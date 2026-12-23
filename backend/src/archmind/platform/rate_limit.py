"""Thread-safe sliding-window rate limiter for auth, PDF generation, and general API routes."""

from __future__ import annotations

import math
import os
import time
from collections import defaultdict, deque
from threading import Lock


class SlidingWindowRateLimiter:
    """In-memory per-key sliding-window rate limiter (use Redis in multi-replica production)."""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max(1, max_requests)
        self.window_seconds = max(1.0, window_seconds)
        self._lock = Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(math.ceil(q[0] + self.window_seconds - now)))
                return False, retry_after
            q.append(now)
            return True, 0


def build_default_limiters() -> dict[str, SlidingWindowRateLimiter]:
    return {
        "auth": SlidingWindowRateLimiter(
            max_requests=int(os.environ.get("ARCHMIND_RATE_LIMIT_AUTH", "20")),
            window_seconds=60.0,
        ),
        "heavy": SlidingWindowRateLimiter(
            max_requests=int(os.environ.get("ARCHMIND_RATE_LIMIT_HEAVY", "15")),
            window_seconds=60.0,
        ),
        "general": SlidingWindowRateLimiter(
            max_requests=int(os.environ.get("ARCHMIND_RATE_LIMIT_GENERAL", "120")),
            window_seconds=60.0,
        ),
    }
