import pytest

from app.db import SessionFactory
from app.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import CarStatus
from app.services.cars import CarChanges, CarService
from app.services.rentals import RentalService
from tests.factories import add_car, add_rental, jan


def test_add_edit_and_list(cars: CarService) -> None:
    first, second = cars.add("Mazda 3", 2022), cars.add("Kia Niro", 2024)
    cars.update(second.id, CarChanges(status=CarStatus.MAINTENANCE, maintenance_until=jan(20)))
    edited, _ = cars.update(first.id, CarChanges(model="Mazda 6"))
    assert edited.model == "Mazda 6"
    assert [car.id for car in cars.list_cars(CarStatus.MAINTENANCE)] == [second.id]
    assert len(cars.list_cars()) == 2


def test_year_must_make_sense(cars: CarService) -> None:
    with pytest.raises(InvalidInputError):
        cars.add("Mazda 3", 2035)


def test_leaving_maintenance_clears_the_estimate(
    sessions: SessionFactory, cars: CarService
) -> None:
    car_id = add_car(sessions, CarStatus.MAINTENANCE, jan(20))
    car, _ = cars.update(car_id, CarChanges(status=CarStatus.AVAILABLE))
    assert (car.status, car.maintenance_until) == (CarStatus.AVAILABLE, None)


def test_in_use_changes_only_through_pickup_and_return(
    sessions: SessionFactory, cars: CarService, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    with pytest.raises(InvalidInputError):
        cars.update(car_id, CarChanges(status=CarStatus.IN_USE))
    rentals.rent_now(car_id, "Dana", jan(18))
    for status in (CarStatus.AVAILABLE, CarStatus.MAINTENANCE):
        with pytest.raises(ConflictError):
            cars.update(car_id, CarChanges(status=status))
    assert cars.get(car_id).status == CarStatus.IN_USE


def test_estimate_needs_maintenance_and_a_future_date(
    sessions: SessionFactory, cars: CarService
) -> None:
    car_id = add_car(sessions)
    with pytest.raises(InvalidInputError):
        cars.update(car_id, CarChanges(maintenance_until=jan(20)))
    with pytest.raises(InvalidInputError):
        cars.update(car_id, CarChanges(status=CarStatus.MAINTENANCE, maintenance_until=jan(10)))


def test_maintenance_reports_the_bookings_it_puts_at_risk(
    sessions: SessionFactory, cars: CarService, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    soon = rentals.book(car_id, "Dana", jan(18), jan(20))
    rentals.book(car_id, "Noam", jan(25), jan(27))
    _, affected = cars.update(
        car_id, CarChanges(status=CarStatus.MAINTENANCE, maintenance_until=jan(22))
    )
    assert [booking.rental_id for booking in affected] == [soon.id]
    _, affected = cars.update(car_id, CarChanges(maintenance_until=jan(26)))
    assert len(affected) == 2


def test_the_estimate_changes_only_when_it_is_mentioned(
    sessions: SessionFactory, cars: CarService
) -> None:
    car_id = add_car(sessions, CarStatus.MAINTENANCE, jan(20))
    kept, _ = cars.update(car_id, CarChanges(status=CarStatus.MAINTENANCE))
    assert kept.maintenance_until == jan(20)
    removed, _ = cars.update(car_id, CarChanges(clear_maintenance_until=True))
    assert (removed.status, removed.maintenance_until) == (CarStatus.MAINTENANCE, None)


def test_maintenance_suggests_replacement_cars(
    sessions: SessionFactory, cars: CarService, rentals: RentalService
) -> None:
    car_id, spare = add_car(sessions), add_car(sessions)
    rentals.book(car_id, "Dana", jan(18), jan(20))
    _, [booking] = cars.update(car_id, CarChanges(status=CarStatus.MAINTENANCE))
    assert [car.id for car in booking.replacement_cars] == [spare]


def test_a_deleted_car_disappears_but_its_history_stays(
    sessions: SessionFactory, cars: CarService, rentals: RentalService
) -> None:
    car_id = add_car(sessions)
    rental = rentals.rent_now(car_id, "Dana", jan(18))
    with pytest.raises(ConflictError):
        cars.delete(car_id)
    rentals.return_car(rental.id)
    cars.delete(car_id)
    assert cars.list_cars() == []
    assert rentals.get(rental.id).car_model == "Mazda 3"
    for action in (
        lambda: cars.get(car_id),
        lambda: cars.delete(car_id),
        lambda: cars.update(car_id, CarChanges(status=CarStatus.AVAILABLE)),
        lambda: rentals.book(car_id, "Noam", jan(20), jan(22)),
    ):
        with pytest.raises(NotFoundError):
            action()


def test_a_booking_blocks_deletion_until_it_expires(
    sessions: SessionFactory, cars: CarService
) -> None:
    booked, no_show = add_car(sessions), add_car(sessions)
    add_rental(sessions, booked, jan(20), jan(22))
    add_rental(sessions, no_show, jan(10), jan(12))
    with pytest.raises(ConflictError):
        cars.delete(booked)
    cars.delete(no_show)
