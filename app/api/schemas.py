"""Shapes of requests and responses. Checks only the form of the input, never business rules."""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import CarStatus
from app.repositories.rentals import RentalState
from app.services.views import RiskReason

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Request(BaseModel):
    # A misspelled field is an error instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CarCreate(Request):
    model: Name
    year: int


class CarUpdate(Request):
    """Send only what changes. Status may be `available` or `maintenance`."""

    model: Name | None = None
    year: int | None = None
    status: CarStatus | None = None
    maintenance_until: date | None = Field(
        None, description="Estimated end of maintenance. Send null to remove it."
    )


class CarOut(Response):
    id: int
    model: str
    year: int
    status: CarStatus
    maintenance_until: date | None


class BookingAtRiskOut(Response):
    rental_id: int
    car_id: int
    car_model: str
    start_date: date
    end_date: date
    reason: RiskReason
    replacement_cars: list[CarOut]


class CarUpdated(Response):
    car: CarOut
    bookings_at_risk: list[BookingAtRiskOut]


class RentNow(Request):
    car_id: int
    customer_name: Name
    end_date: date = Field(description="Planned return. Must be after today.")


class BookingCreate(Request):
    car_id: int
    customer_name: Name
    start_date: date
    end_date: date = Field(description="Planned return. The car can be booked again from this day.")


class Extension(Request):
    end_date: date


class RentalOut(Response):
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


class FleetStatisticsOut(Response):
    total_cars: int
    cars_by_status: dict[CarStatus, int]
    rentable_now: int
    ongoing_rentals: int
    overdue_rentals: int
    upcoming_bookings: int


class ErrorOut(BaseModel):
    detail: str
