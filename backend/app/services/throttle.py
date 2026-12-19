"""Small helpers for being a polite client of public APIs."""
import asyncio
import datetime as dt
import time
from collections import OrderedDict, deque
from typing import Generic, TypeVar

T = TypeVar("T")


class TooManyWaiters(Exception):
    """Raised when too many callers are already queued for an upstream slot."""


class OutboundLimiter:
    """Spaces outgoing calls at least `min_interval` seconds apart (FIFO)."""

    def __init__(self, min_interval: float, max_waiters: int = 1000) -> None:
        self.min_interval = min_interval
        self.max_waiters = max_waiters
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._waiters = 0

    async def wait(self) -> None:
        if self._waiters >= self.max_waiters:
            raise TooManyWaiters
        self._waiters += 1
        try:
            async with self._lock:
                delay = self._last + self.min_interval - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                self._last = time.monotonic()
        finally:
            self._waiters -= 1


class TTLCache(Generic[T]):
    """Tiny in-process LRU cache with per-entry expiry."""

    def __init__(self, ttl: float, max_size: int) -> None:
        self.ttl = ttl
        self.max_size = max_size
        self._data: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str) -> T | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires < time.monotonic():
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: T) -> None:
        if self.ttl <= 0:
            return
        self._data[key] = (time.monotonic() + self.ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_size:
            self._data.popitem(last=False)


class AttemptLimiter:
    """Sliding-window counter of recent events per key (used for failed logins). In-process, per worker."""

    def __init__(self, max_events: int, window: float, max_keys: int = 10_000) -> None:
        self.max_events = max_events
        self.window = window
        self.max_keys = max_keys
        self._events: OrderedDict[str, deque[float]] = OrderedDict()

    def _prune(self, key: str, now: float) -> deque[float]:
        events = self._events.get(key)
        if events is None:
            return deque()
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            del self._events[key]
        return events

    def retry_after(self, key: str) -> int:
        """Seconds until `key` may try again; 0 when it is not blocked."""
        now = time.monotonic()
        events = self._prune(key, now)
        if len(events) < self.max_events:
            return 0
        return max(1, int(events[0] + self.window - now) + 1)

    def record(self, key: str) -> None:
        now = time.monotonic()
        self._prune(key, now)
        self._events.setdefault(key, deque()).append(now)
        self._events.move_to_end(key)
        while len(self._events) > self.max_keys:
            self._events.popitem(last=False)

    def reset(self, key: str) -> None:
        self._events.pop(key, None)


class DailyBudget:
    """Caps how many paid calls this process makes per UTC day."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._day = dt.datetime.now(dt.UTC).date()
        self._used = 0

    def try_spend(self) -> bool:
        today = dt.datetime.now(dt.UTC).date()
        if today != self._day:
            self._day, self._used = today, 0
        if self._used >= self.limit:
            return False
        self._used += 1
        return True
