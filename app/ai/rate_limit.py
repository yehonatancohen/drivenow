import time
from collections import defaultdict, deque
from collections.abc import Callable
from threading import Lock

from app.errors import RateLimitedError


class RateLimiter:
    """Limits questions per employee per minute, to keep the cost under control.

    Counts in memory, so several server processes would each allow the full number.
    """

    def __init__(self, per_minute: int, timer: Callable[[], float] = time.monotonic) -> None:
        self._per_minute = per_minute
        self._timer = timer
        self._recent: dict[int, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, employee_id: int) -> None:
        now = self._timer()
        with self._lock:
            recent = self._recent[employee_id]
            while recent and now - recent[0] >= 60:
                recent.popleft()
            if len(recent) >= self._per_minute:
                raise RateLimitedError("Too many questions. Try again in a minute.")
            recent.append(now)
