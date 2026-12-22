from datetime import UTC, date, datetime

import pytest

from app.models import Rental, Role
from app.repositories.rentals import RentalState
from app.services.views import rental_state

TODAY = date(2027, 1, 15)
MOMENT = datetime(2027, 1, 10, tzinfo=UTC)


def make(end: date, **timestamps: datetime) -> Rental:
    return Rental(start_date=date(2027, 1, 10), end_date=end, **timestamps)


@pytest.mark.parametrize(
    ("rental", "expected"),
    [
        (make(date(2027, 1, 16)), RentalState.BOOKED),
        (make(date(2027, 1, 15)), RentalState.EXPIRED),
        (make(date(2027, 1, 12), picked_up_at=MOMENT), RentalState.ACTIVE),
        (make(date(2027, 1, 16), picked_up_at=MOMENT, returned_at=MOMENT), RentalState.RETURNED),
        (make(date(2027, 1, 16), cancelled_at=MOMENT), RentalState.CANCELLED),
    ],
)
def test_state_comes_from_timestamps_and_dates(rental: Rental, expected: RentalState) -> None:
    assert rental_state(rental, TODAY) == expected


def test_each_role_includes_the_ones_below_it() -> None:
    assert Role.ADMIN.includes(Role.OPERATOR)
    assert Role.OPERATOR.includes(Role.OPERATOR)
    assert not Role.VIEWER.includes(Role.OPERATOR)
