"""What services return: plain values, detached from the database session."""

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from app.models import Car, CarStatus, Rental, Role
from app.repositories.rentals import RentalState


@dataclass(frozen=True)
class EmployeeView:
    id: int
    name: str
    role: Role


@dataclass(frozen=True)
class CarView:
    id: int
    model: str
    year: int
    status: CarStatus
    maintenance_until: date | None

    @classmethod
    def of(cls, car: Car) -> "CarView":
        return cls(car.id, car.model, car.year, CarStatus(car.status), car.maintenance_until)


@dataclass(frozen=True)
class RentalView:
    id: int
    car_id: int
    car_model: str
    customer_name: str
    start_date: date
    end_date: date
    state: RentalState
    is_overdue: bool
    days_overdue: int
    picked_up_at: datetime | None
    returned_at: datetime | None
    cancelled_at: datetime | None

    @classmethod
    def of(cls, rental: Rental, car: Car, today: date) -> "RentalView":
        state = rental_state(rental, today)
        is_overdue = state == RentalState.ACTIVE and rental.end_date < today
        return cls(
            id=rental.id,
            car_id=rental.car_id,
            car_model=car.model,
            customer_name=rental.customer_name,
            start_date=rental.start_date,
            end_date=rental.end_date,
            state=state,
            is_overdue=is_overdue,
            days_overdue=(today - rental.end_date).days if is_overdue else 0,
            picked_up_at=rental.picked_up_at,
            returned_at=rental.returned_at,
            cancelled_at=rental.cancelled_at,
        )


def rental_state(rental: Rental, today: date) -> RentalState:
    if rental.cancelled_at is not None:
        return RentalState.CANCELLED
    if rental.returned_at is not None:
        return RentalState.RETURNED
    if rental.picked_up_at is not None:
        return RentalState.ACTIVE
    return RentalState.BOOKED if rental.end_date > today else RentalState.EXPIRED


class RiskReason(StrEnum):
    CAR_IS_LATE = "previous customer has not returned the car"
    CAR_IN_MAINTENANCE = "car is not expected back from maintenance in time"


@dataclass(frozen=True)
class BookingAtRisk:
    """A customer who is about to arrive and may find no car. Holds no customer name on purpose."""

    rental_id: int
    car_id: int
    car_model: str
    start_date: date
    end_date: date
    reason: RiskReason
    replacement_cars: list[CarView] = field(default_factory=list)


@dataclass(frozen=True)
class FleetStatistics:
    total_cars: int
    cars_by_status: dict[CarStatus, int]
    rentable_now: int
    ongoing_rentals: int
    overdue_rentals: int
    upcoming_bookings: int
