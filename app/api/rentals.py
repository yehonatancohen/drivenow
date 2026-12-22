from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import Limit, Offset, ServicesDep, require
from app.api.schemas import BookingAtRiskOut, BookingCreate, Extension, RentalOut, RentNow
from app.models import Role
from app.repositories.rentals import RentalState
from app.services.views import BookingAtRisk, RentalView

# Rentals contain customer details, so every route here needs at least the operator role.
router = APIRouter(tags=["rentals"], dependencies=[Depends(require(Role.OPERATOR))])


@router.post("/rentals", response_model=RentalOut, status_code=status.HTTP_201_CREATED)
def rent_now(body: RentNow, services: ServicesDep) -> RentalView:
    """The customer takes the car now. The rental starts today."""
    return services.rentals.rent_now(body.car_id, body.customer_name, body.end_date)


@router.post("/bookings", response_model=RentalOut, status_code=status.HTTP_201_CREATED)
def book(body: BookingCreate, services: ServicesDep) -> RentalView:
    """Reserve a car for given dates. It becomes in use only at pickup."""
    return services.rentals.book(body.car_id, body.customer_name, body.start_date, body.end_date)


@router.get("/bookings/at-risk", response_model=list[BookingAtRiskOut])
def bookings_at_risk(
    services: ServicesDep, days_ahead: Annotated[int, Query(ge=0, le=90)] = 7
) -> list[BookingAtRisk]:
    """Bookings starting soon whose car is late or in maintenance, with possible replacements."""
    return services.fleet.bookings_at_risk(days_ahead)


@router.get("/rentals", response_model=list[RentalOut])
def list_rentals(
    services: ServicesDep,
    state: RentalState | None = None,
    car_id: int | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[RentalView]:
    return services.rentals.list_rentals(state, car_id, limit, offset)


@router.get("/rentals/{rental_id}", response_model=RentalOut)
def get_rental(rental_id: int, services: ServicesDep) -> RentalView:
    return services.rentals.get(rental_id)


@router.post("/rentals/{rental_id}/pickup", response_model=RentalOut)
def pick_up(rental_id: int, services: ServicesDep) -> RentalView:
    return services.rentals.pick_up(rental_id)


@router.post("/rentals/{rental_id}/return", response_model=RentalOut)
def return_car(rental_id: int, services: ServicesDep) -> RentalView:
    return services.rentals.return_car(rental_id)


@router.post("/rentals/{rental_id}/extend", response_model=RentalOut)
def extend(rental_id: int, body: Extension, services: ServicesDep) -> RentalView:
    return services.rentals.extend(rental_id, body.end_date)


@router.post("/rentals/{rental_id}/cancel", response_model=RentalOut)
def cancel(rental_id: int, services: ServicesDep) -> RentalView:
    return services.rentals.cancel(rental_id)
