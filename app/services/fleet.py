from datetime import date, timedelta

from app.clock import Clock
from app.db import SessionFactory, transaction
from app.errors import InvalidInputError
from app.models import Car, Rental
from app.repositories.cars import CarRepository
from app.repositories.rentals import RentalRepository
from app.services.views import BookingAtRisk, CarView, FleetStatistics, RiskReason


class FleetService:
    """Read-only questions about the whole fleet, shared by the API and the assistant."""

    def __init__(self, sessions: SessionFactory, clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock

    def rentable_now(self, limit: int | None = 100) -> list[CarView]:
        """Cars that can be handed to a customer now, so not a car reserved for today."""
        with transaction(self._sessions) as session:
            cars = CarRepository(session).rentable_now(self._clock.today(), limit)
            return [CarView.of(car) for car in cars]

    def free_for(self, start: date, end: date, limit: int | None = 100) -> list[CarView]:
        today = self._clock.today()
        if start < today:
            raise InvalidInputError("The start date cannot be in the past.")
        if end <= start:
            raise InvalidInputError("The end date must be after the start date.")
        with transaction(self._sessions) as session:
            cars = CarRepository(session).free_for(start, end, today, limit)
            return [CarView.of(car) for car in cars]

    def statistics(self) -> FleetStatistics:
        today = self._clock.today()
        with transaction(self._sessions) as session:
            cars, rentals = CarRepository(session), RentalRepository(session)
            by_status = cars.count_by_status()
            return FleetStatistics(
                total_cars=sum(by_status.values()),
                cars_by_status=by_status,
                rentable_now=cars.count_rentable_now(today),
                ongoing_rentals=rentals.count_active(),
                overdue_rentals=rentals.count_overdue(today),
                upcoming_bookings=rentals.count_booked(today),
            )

    def bookings_at_risk(
        self, days_ahead: int = 7, limit: int | None = 100, replacements: int = 3
    ) -> list[BookingAtRisk]:
        """Customers who arrive soon and may find no car, with cars that could replace it."""
        today = self._clock.today()
        with transaction(self._sessions) as session:
            cars = CarRepository(session)
            rows = RentalRepository(session).at_risk(
                today, today + timedelta(days=days_ahead), None, limit
            )
            return [
                describe_risk(
                    rental,
                    car,
                    late,
                    [
                        CarView.of(free)
                        for free in cars.free_for(
                            max(rental.start_date, today), rental.end_date, today, replacements
                        )
                    ],
                )
                for rental, car, late in rows
            ]


def describe_risk(
    rental: Rental, car: Car, late: bool, replacement_cars: list[CarView] | None = None
) -> BookingAtRisk:
    return BookingAtRisk(
        rental_id=rental.id,
        car_id=car.id,
        car_model=car.model,
        start_date=rental.start_date,
        end_date=rental.end_date,
        reason=RiskReason.CAR_IS_LATE if late else RiskReason.CAR_IN_MAINTENANCE,
        replacement_cars=replacement_cars or [],
    )
