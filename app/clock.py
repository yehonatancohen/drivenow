"""The only place that knows what time it is.

Business rules depend on "today". Taking it from one object keeps the time zone consistent and lets
tests and evaluations run on a fixed date.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


class Clock:
    def __init__(self, timezone: str) -> None:
        self._timezone = ZoneInfo(timezone)

    def now(self) -> datetime:
        """Current moment in UTC, for timestamps."""
        return datetime.now(UTC)

    def today(self) -> date:
        """Current date where the business operates."""
        return self.now().astimezone(self._timezone).date()


class FixedClock(Clock):
    """A clock stopped at one moment."""

    def __init__(self, moment: datetime, timezone: str = "Asia/Jerusalem") -> None:
        super().__init__(timezone)
        self._moment = moment

    def now(self) -> datetime:
        return self._moment
