import pytest

from app.ai.rate_limit import RateLimiter
from app.errors import RateLimitedError


def test_the_limit_is_per_employee_and_resets_after_a_minute() -> None:
    now = 0.0
    limiter = RateLimiter(per_minute=2, timer=lambda: now)
    limiter.check(1)
    limiter.check(1)
    with pytest.raises(RateLimitedError):
        limiter.check(1)
    limiter.check(2)
    now = 60.0
    limiter.check(1)
