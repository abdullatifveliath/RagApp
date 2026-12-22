"""Tiny in-memory rate limiter, to stop password guessing.

"At most N events per key in the last `window` seconds." Counts live in this process's
memory: they reset when the server restarts, and each server copy counts separately. That's
fine for one small server. With several copies you'd keep the counts in Redis instead.
"""

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, max_events: int, window_seconds: int):
        self.max_events = max_events
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        events = self._events[key]
        while events and events[0] <= now - self.window:
            events.popleft()
        return events

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            blocked = len(self._recent(key, time.monotonic())) >= self.max_events
            if not self._events[key]:
                del self._events[key]  # don't keep empty entries for every key ever seen
            return blocked

    def record(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._recent(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


# Failed logins: 5 per account and 20 per network address, per 15 minutes.
failed_logins_per_email = RateLimiter(max_events=5, window_seconds=15 * 60)
failed_logins_per_ip = RateLimiter(max_events=20, window_seconds=15 * 60)
# New accounts: 10 per network address per hour.
signups_per_ip = RateLimiter(max_events=10, window_seconds=60 * 60)

ALL = (failed_logins_per_email, failed_logins_per_ip, signups_per_ip)
