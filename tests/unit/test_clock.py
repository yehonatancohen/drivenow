"""Time zones and clock changes. In 2027 clocks change on 26 March and 31 October in Israel, and on
14 March and 7 November in the United States."""

import time
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest

from app.clock import FixedClock

ISRAEL, NEW_YORK = "Asia/Jerusalem", "America/New_York"


@pytest.mark.parametrize(
    ("utc", "timezone", "expected"),
    [
        # Midnight in Israel is 22:00 UTC in winter and 21:00 UTC in summer.
        ("2027-01-14T21:59", ISRAEL, date(2027, 1, 14)),
        ("2027-01-14T22:00", ISRAEL, date(2027, 1, 15)),
        ("2027-07-14T20:59", ISRAEL, date(2027, 7, 14)),
        ("2027-07-14T21:00", ISRAEL, date(2027, 7, 15)),
        # The day clocks go forward has 23 hours, from 22:00 to 21:00 UTC.
        ("2027-03-25T22:00", ISRAEL, date(2027, 3, 26)),
        ("2027-03-26T00:00", ISRAEL, date(2027, 3, 26)),
        ("2027-03-26T20:59", ISRAEL, date(2027, 3, 26)),
        ("2027-03-26T21:00", ISRAEL, date(2027, 3, 27)),
        # The day clocks go back has 25 hours, from 21:00 to 22:00 UTC.
        ("2027-10-30T21:00", ISRAEL, date(2027, 10, 31)),
        ("2027-10-31T21:59", ISRAEL, date(2027, 10, 31)),
        ("2027-10-31T22:00", ISRAEL, date(2027, 11, 1)),
        # The same moment is already the next day in Israel, also between the two clock changes.
        ("2027-03-20T22:30", ISRAEL, date(2027, 3, 21)),
        ("2027-03-20T22:30", NEW_YORK, date(2027, 3, 20)),
        # Midnight in New York after its own clock change.
        ("2027-03-15T03:59", NEW_YORK, date(2027, 3, 14)),
        ("2027-03-15T04:00", NEW_YORK, date(2027, 3, 15)),
    ],
)
def test_today_is_the_date_where_the_business_is(utc: str, timezone: str, expected: date) -> None:
    moment = datetime.fromisoformat(utc).replace(tzinfo=UTC)
    assert FixedClock(moment, timezone).today() == expected


@pytest.fixture(params=["America/New_York", "Asia/Tokyo", "UTC"])
def computer_timezone(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Run on a computer that is set to another country."""
    if not hasattr(time, "tzset"):
        pytest.skip("This system cannot change its time zone while running.")
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("computer_timezone")
def test_the_time_zone_of_the_computer_does_not_matter() -> None:
    clock = FixedClock(datetime(2027, 1, 14, 22, 30, tzinfo=UTC), ISRAEL)
    assert clock.today() == date(2027, 1, 15)
