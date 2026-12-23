"""Requests that arrive at the same moment, each on its own database connection.

Every test repeats its race on several cars, and checks the rows that remain, not only the answers.
"""

from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app.clock import FixedClock
from app.db import SessionFactory
from app.errors import DriveNowError
from app.models import CarStatus
from app.repositories.rentals import RentalState
from app.services.cars import CarChanges, CarService
from app.services.rentals import RentalService
from tests.factories import TODAY, add_car, jan

ROUNDS = 10


def race(*actions: Callable[[], object]) -> list[str]:
    """Start all actions together. Returns "ok" or the error type of each."""
    barrier = Barrier(len(actions))

    def run(action: Callable[[], object]) -> str:
        barrier.wait()
        try:
            action()
            return "ok"
        except DriveNowError as error:
            return type(error).__name__

    with ThreadPoolExecutor(len(actions)) as pool:
        return list(pool.map(run, actions))


@pytest.fixture(params=range(ROUNDS))
def car_id(request: pytest.FixtureRequest, sessions: SessionFactory) -> int:
    return add_car(sessions)


def test_ten_customers_rent_the_same_car_now(
    car_id: int, rentals: RentalService, cars: CarService
) -> None:
    results = race(*[lambda: rentals.rent_now(car_id, "Dana", jan(18))] * 10)
    assert Counter(results) == {"ok": 1, "ConflictError": 9}
    assert len(rentals.list_rentals(car_id=car_id)) == 1
    assert cars.get(car_id).status == CarStatus.IN_USE


def test_ten_overlapping_bookings(car_id: int, rentals: RentalService) -> None:
    def book(shift: int) -> Callable[[], object]:
        return lambda: rentals.book(car_id, "Dana", jan(18 + shift), jan(22 + shift))

    results = race(*[book(number % 3) for number in range(10)])
    assert Counter(results) == {"ok": 1, "ConflictError": 9}
    assert len(rentals.list_rentals(car_id=car_id)) == 1


def test_bookings_for_different_dates_all_succeed(car_id: int, rentals: RentalService) -> None:
    def book(day: int) -> Callable[[], object]:
        return lambda: rentals.book(car_id, "Dana", jan(day), jan(day + 1))

    assert race(*[book(day) for day in range(16, 26)]) == ["ok"] * 10
    assert len(rentals.list_rentals(RentalState.BOOKED, car_id)) == 10


def test_pickup_against_maintenance(car_id: int, rentals: RentalService, cars: CarService) -> None:
    booking = rentals.book(car_id, "Dana", TODAY, jan(18))
    results = race(
        lambda: rentals.pick_up(booking.id),
        lambda: cars.update(car_id, CarChanges(status=CarStatus.MAINTENANCE)),
    )
    assert results.count("ok") == 1
    state, status = rentals.get(booking.id).state, cars.get(car_id).status
    assert (state, status) in {
        (RentalState.ACTIVE, CarStatus.IN_USE),
        (RentalState.BOOKED, CarStatus.MAINTENANCE),
    }


def test_deletion_against_booking(car_id: int, rentals: RentalService, cars: CarService) -> None:
    results = race(
        lambda: cars.delete(car_id),
        *[lambda: rentals.book(car_id, "Dana", jan(20), jan(22))] * 5,
    )
    assert results.count("ok") == 1
    car_was_deleted = results[0] == "ok"
    assert len(rentals.list_rentals(car_id=car_id)) == (0 if car_was_deleted else 1)
    assert len(cars.list_cars()) == (0 if car_was_deleted else 1)


def test_double_return(car_id: int, rentals: RentalService, cars: CarService) -> None:
    rental = rentals.rent_now(car_id, "Dana", jan(18))
    results = race(*[lambda: rentals.return_car(rental.id)] * 5)
    assert Counter(results) == {"ok": 1, "ConflictError": 4}
    assert cars.get(car_id).status == CarStatus.AVAILABLE


def test_extension_against_booking(car_id: int, rentals: RentalService) -> None:
    rental = rentals.rent_now(car_id, "Dana", jan(18))
    results = race(
        lambda: rentals.extend(rental.id, jan(22)),
        lambda: rentals.book(car_id, "Noam", jan(20), jan(24)),
    )
    assert Counter(results) == {"ok": 1, "ConflictError": 1}
    extended = rentals.get(rental.id).end_date == jan(22)
    assert len(rentals.list_rentals(RentalState.BOOKED, car_id)) == (0 if extended else 1)


def test_the_database_still_protects_when_the_lock_is_missing(
    car_id: int, sessions: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock keeps order. The constraints are the guarantee if some code forgets to lock."""
    from app.repositories.cars import CarRepository

    monkeypatch.setattr(CarRepository, "lock", CarRepository.get)
    monkeypatch.setattr(CarRepository, "is_free_for", lambda *args, **kwargs: True)
    rentals = RentalService(sessions, clock)
    rentals.book(car_id, "Dana", jan(20), jan(24))
    results = race(*[lambda: rentals.book(car_id, "Noam", jan(22), jan(26))] * 5)
    assert results == ["ConflictError"] * 5
    assert len(rentals.list_rentals(car_id=car_id)) == 1
