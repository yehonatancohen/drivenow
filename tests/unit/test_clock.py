from datetime import UTC, date, datetime

from app.clock import FixedClock


def test_today_follows_the_business_time_zone_not_utc() -> None:
    """At 00:30 in Israel it is still the previous day in UTC."""
    clock = FixedClock(datetime(2027, 1, 14, 22, 30, tzinfo=UTC), "Asia/Jerusalem")
    assert clock.today() == date(2027, 1, 15)
