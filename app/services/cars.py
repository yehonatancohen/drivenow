import logging
from dataclasses import dataclass
from datetime import date

from app.clock import Clock
from app.db import SessionFactory, transaction
from app.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import Car, CarStatus
from app.repositories.cars import CarRepository
from app.repositories.rentals import RentalRepository
from app.services.fleet import describe_risk
from app.services.views import BookingAtRisk, CarView

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CarChanges:
    """Fields left as None stay as they are."""

    model: str | None = None
    year: int | None = None
    status: CarStatus | None = None
    maintenance_until: date | None = None
    # Set when the estimate was explicitly removed, as opposed to not mentioned.
    clear_maintenance_until: bool = False


class CarService:
    """Rules for the cars themselves. Each method is one database transaction."""

    def __init__(self, sessions: SessionFactory, clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock

    def add(self, model: str, year: int) -> CarView:
        self._check_year(year)
        with transaction(self._sessions) as session:
            car = Car(model=model, year=year, status=CarStatus.AVAILABLE)
            CarRepository(session).add(car)
        logger.info("car.added", extra={"car_id": car.id})
        return CarView.of(car)

    def get(self, car_id: int) -> CarView:
        with transaction(self._sessions) as session:
            return CarView.of(_found(CarRepository(session).get(car_id), car_id))

    def list_cars(
        self, status: CarStatus | None = None, limit: int | None = 100, offset: int = 0
    ) -> list[CarView]:
        with transaction(self._sessions) as session:
            return [
                CarView.of(car) for car in CarRepository(session).list_all(status, limit, offset)
            ]

    def update(self, car_id: int, changes: CarChanges) -> tuple[CarView, list[BookingAtRisk]]:
        """Edit a car. Also returns the bookings that its maintenance now puts at risk."""
        if changes.year is not None:
            self._check_year(changes.year)
        today = self._clock.today()
        with transaction(self._sessions) as session:
            cars = CarRepository(session)
            car = _found(cars.lock(car_id), car_id)
            if changes.model is not None:
                car.model = changes.model
            if changes.year is not None:
                car.year = changes.year
            session.flush()
            clears_estimate = (
                changes.clear_maintenance_until and car.status == CarStatus.MAINTENANCE
            )
            if changes.status or changes.maintenance_until or clears_estimate:
                self._change_status(cars, car, changes)
                session.refresh(car)
            at_risk = RentalRepository(session).at_risk(today, None, car_id, limit=100)
            affected = [
                describe_risk(cars, rental, car, late, today) for rental, car, late in at_risk
            ]
        logger.info(
            "car.updated",
            extra={"car_id": car_id, "status": car.status, "bookings_at_risk": len(affected)},
        )
        return CarView.of(car), affected

    def delete(self, car_id: int) -> None:
        """Deleting is final. The row stays so that past rentals still point to a real car."""
        with transaction(self._sessions) as session:
            cars = CarRepository(session)
            # Booking takes the same lock, so none can appear between the check and the delete.
            _found(cars.lock(car_id), car_id)
            if RentalRepository(session).has_open(car_id, self._clock.today()):
                raise ConflictError("The car is rented or booked, so it cannot be deleted.")
            cars.mark_deleted(car_id, self._clock.now())
        logger.info("car.deleted", extra={"car_id": car_id})

    def _change_status(self, cars: CarRepository, car: Car, changes: CarChanges) -> None:
        """Employees move cars only between available and maintenance.

        Pickup and return are the only way in and out of in_use, so the status always matches the
        rentals.
        """
        new = changes.status or CarStatus(car.status)
        until = changes.maintenance_until
        if changes.status == CarStatus.IN_USE:
            raise InvalidInputError("A car becomes in_use only when a customer picks it up.")
        if car.status == CarStatus.IN_USE:
            raise ConflictError("The car is with a customer. Register its return first.")
        if until is not None and new != CarStatus.MAINTENANCE:
            raise InvalidInputError("maintenance_until is only for a car in maintenance.")
        if until is not None and until < self._clock.today():
            raise InvalidInputError("maintenance_until cannot be in the past.")
        if until is None and new == CarStatus.MAINTENANCE and not changes.clear_maintenance_until:
            # Not mentioned, so it stays as it is.
            until = car.maintenance_until
        if not cars.change_status(car.id, CarStatus(car.status), new, until):
            raise ConflictError("The car's status has just changed. Check it and try again.")

    def _check_year(self, year: int) -> None:
        newest = self._clock.today().year + 1
        if not 1950 <= year <= newest:
            raise InvalidInputError(f"The year must be between 1950 and {newest}.")


def _found(car: Car | None, car_id: int) -> Car:
    if car is None:
        raise NotFoundError(f"Car {car_id} does not exist.")
    return car
