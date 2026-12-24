from datetime import UTC, date, datetime

import pytest

from app.clock import FixedClock
from app.db import SessionFactory
from app.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import CarStatus
from app.repositories.rentals import RentalState
from app.services.cars import CarService
from app.services.rentals import RentalService
from tests.factories import TODAY, add_car, add_late_car, add_rental, jan


def test_renting_now_hands_over_the_car(
    sessions: SessionFactory, rentals: RentalService, cars: CarService
) -> None:
    car_id = add_car(sessions)
    rental = rentals.rent_now(car_id, "Dana", jan(18))
    assert (rental.state, rental.start_date) == (RentalState.ACTIVE, TODAY)
    assert cars.get(car_id).status == CarStatus.IN_USE


def test_booking_reserves_dates_but_leaves_the_car_on_the_lot(
    sessions: SessionFactory, rentals: RentalService, cars: CarService
) -> None:
    car_id = add_car(sessions)
    assert rentals.book(car_id, "Dana", jan(20), jan(22)).state == RentalState.BOOKED
    assert cars.get(car_id).status == CarStatus.AVAILABLE


def test_full_life_of_a_rental(
    sessions: SessionFactory, rentals: RentalService, cars: CarService
) -> None:
    car_id = add_car(sessions)
    booking = rentals.book(car_id, "Dana", TODAY, jan(18))
    assert rentals.pick_up(booking.id).state == RentalState.ACTIVE
    assert rentals.extend(booking.id, jan(20)).end_date == jan(20)
    assert rentals.return_car(booking.id).state == RentalState.RETURNED
    assert cars.get(car_id).status == CarStatus.AVAILABLE
    # Returned early, so the remaining dates are free again.
    rentals.book(car_id, "Noam", jan(16), jan(19))


@pytest.mark.parametrize(
    ("start", "end"),
    [(jan(20), jan(20)), (jan(20), jan(19)), (jan(14), jan(20))],
    ids=["same day", "end before start", "start in the past"],
)
def test_invalid_dates_are_rejected(
    sessions: SessionFactory, rentals: RentalService, start: date, end: date
) -> None:
    with pytest.raises(InvalidInputError):
        rentals.book(add_car(sessions), "Dana", start, end)


def test_unknown_car_and_rental(sessions: SessionFactory, rentals: RentalService) -> None:
    with pytest.raises(NotFoundError):
        rentals.book(99, "Dana", jan(20), jan(22))
    with pytest.raises(NotFoundError):
        rentals.return_car(99)


def test_overlapping_booking_is_rejected(sessions: SessionFactory, rentals: RentalService) -> None:
    car_id = add_car(sessions)
    rentals.book(car_id, "Dana", jan(20), jan(24))
    with pytest.raises(ConflictError):
        rentals.book(car_id, "Noam", jan(23), jan(26))
    rentals.book(car_id, "Noam", jan(24), jan(26))


def test_a_reserved_car_cannot_be_rented_past_the_reservation(
    sessions: SessionFactory, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    rentals.book(car_id, "Dana", jan(17), jan(20))
    with pytest.raises(ConflictError):
        rentals.rent_now(car_id, "Noam", jan(18))
    rentals.rent_now(car_id, "Noam", jan(17))


@pytest.mark.parametrize(
    ("until", "start", "allowed"),
    [
        (jan(20), jan(20), True),
        (jan(20), jan(19), False),
        (None, jan(30), False),
        (jan(10), jan(30), False),
    ],
    ids=["from the estimate", "before the estimate", "no estimate", "estimate already passed"],
)
def test_booking_a_car_in_maintenance(
    sessions: SessionFactory,
    rentals: RentalService,
    until: date | None,
    start: date,
    allowed: bool,
) -> None:
    car_id = add_car(sessions, CarStatus.MAINTENANCE, until)
    if allowed:
        rentals.book(car_id, "Dana", start, jan(31))
    else:
        with pytest.raises(ConflictError):
            rentals.book(car_id, "Dana", start, jan(31))


def test_a_car_in_maintenance_cannot_leave_the_lot(
    sessions: SessionFactory, rentals: RentalService
) -> None:
    """Even when the estimate says it should be ready today."""
    car_id = add_car(sessions, CarStatus.MAINTENANCE, TODAY)
    with pytest.raises(ConflictError):
        rentals.rent_now(car_id, "Dana", jan(18))
    assert rentals.list_rentals(car_id=car_id) == [], "the booking must be undone as well"
    booking = rentals.book(car_id, "Dana", TODAY, jan(18))
    with pytest.raises(ConflictError):
        rentals.pick_up(booking.id)


def test_a_late_car_cannot_be_promised(sessions: SessionFactory, rentals: RentalService) -> None:
    with pytest.raises(ConflictError):
        rentals.book(add_late_car(sessions), "Dana", jan(25), jan(27))


def test_pickup_only_within_the_booked_dates(
    sessions: SessionFactory, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    future = rentals.book(car_id, "Dana", jan(20), jan(22))
    missed = add_rental(sessions, car_id, jan(10), TODAY)
    for rental_id in (future.id, missed):
        with pytest.raises(ConflictError):
            rentals.pick_up(rental_id)


def test_a_finished_rental_stays_finished(sessions: SessionFactory, rentals: RentalService) -> None:
    rental = rentals.rent_now(add_car(sessions), "Dana", jan(18))
    rentals.return_car(rental.id)
    with pytest.raises(ConflictError):
        rentals.return_car(rental.id)
    with pytest.raises(ConflictError):
        rentals.extend(rental.id, jan(20))
    with pytest.raises(ConflictError):
        rentals.cancel(rental.id)


def test_extension_cannot_run_into_the_next_booking(
    sessions: SessionFactory, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    rental = rentals.rent_now(car_id, "Dana", jan(18))
    rentals.book(car_id, "Noam", jan(20), jan(22))
    with pytest.raises(ConflictError, match="already booked"):
        rentals.extend(rental.id, jan(21))
    with pytest.raises(InvalidInputError):
        rentals.extend(rental.id, jan(17))
    assert rentals.extend(rental.id, jan(20)).end_date == jan(20)


def test_cancelling_frees_the_dates(sessions: SessionFactory, rentals: RentalService) -> None:
    car_id = add_car(sessions)
    booking = rentals.book(car_id, "Dana", jan(20), jan(22))
    assert rentals.cancel(booking.id).state == RentalState.CANCELLED
    rentals.book(car_id, "Noam", jan(20), jan(22))


def test_a_late_rental_can_be_extended_after_cancelling_an_expired_booking(
    sessions: SessionFactory, rentals: RentalService
) -> None:
    car_id = add_car(sessions, CarStatus.IN_USE)
    late = add_rental(sessions, car_id, jan(8), jan(10), picked_up=True)
    no_show = add_rental(sessions, car_id, jan(10), jan(12))
    with pytest.raises(ConflictError):
        rentals.extend(late, jan(18))
    rentals.cancel(no_show)
    assert rentals.extend(late, jan(18)).end_date == jan(18)


def test_overdue_starts_the_day_after_the_planned_return(sessions: SessionFactory) -> None:
    rental_id = add_rental(
        sessions, add_car(sessions, CarStatus.IN_USE), jan(10), jan(15), picked_up=True
    )
    due_today = RentalService(sessions, FixedClock(datetime(2027, 1, 15, 10, tzinfo=UTC)))
    day_after = RentalService(sessions, FixedClock(datetime(2027, 1, 16, 10, tzinfo=UTC)))
    assert not due_today.get(rental_id).is_overdue
    assert day_after.get(rental_id).is_overdue
    assert (due_today.get(rental_id).days_overdue, day_after.get(rental_id).days_overdue) == (0, 1)


def test_list_by_state(sessions: SessionFactory, rentals: RentalService) -> None:
    """The SQL filters and the Python state must agree on every rental."""
    car_id = add_car(sessions)
    add_rental(sessions, car_id, jan(1), jan(5))
    rentals.cancel(rentals.book(car_id, "Dana", jan(20), jan(22)).id)
    rentals.return_car(rentals.rent_now(car_id, "Dana", jan(18)).id)
    rentals.rent_now(car_id, "Dana", jan(18))
    rentals.book(car_id, "Dana", jan(25), jan(28))
    for state in RentalState:
        assert [rental.state for rental in rentals.list_rentals(state)] == [state]


def test_a_rental_across_a_clock_change(sessions: SessionFactory) -> None:
    """Rentals are counted in days, so a day of 23 hours changes nothing."""
    car_id = add_car(sessions)
    before = RentalService(sessions, FixedClock(datetime(2027, 3, 25, 23, 30, tzinfo=UTC)))
    rental = before.rent_now(car_id, "Dana", date(2027, 3, 27))
    assert rental.start_date == date(2027, 3, 26)
    # 23:30 on the return day, already summer time: due today and not late.
    last_minutes = RentalService(sessions, FixedClock(datetime(2027, 3, 27, 20, 30, tzinfo=UTC)))
    assert not last_minutes.get(rental.id).is_overdue
    next_day = RentalService(sessions, FixedClock(datetime(2027, 3, 27, 21, 0, tzinfo=UTC)))
    assert next_day.get(rental.id).days_overdue == 1
