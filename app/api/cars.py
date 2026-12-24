from datetime import date

from fastapi import APIRouter, Depends, status

from app.api.dependencies import Limit, Offset, ServicesDep, require
from app.api.schemas import CarCreate, CarOut, CarUpdate, CarUpdated, FleetStatisticsOut
from app.errors import InvalidInputError
from app.models import CarStatus, Role
from app.services.cars import CarChanges
from app.services.views import CarView, FleetStatistics

router = APIRouter(tags=["cars"])

viewer = Depends(require(Role.VIEWER))
operator = Depends(require(Role.OPERATOR))
admin = Depends(require(Role.ADMIN))


@router.post(
    "/cars", response_model=CarOut, status_code=status.HTTP_201_CREATED, dependencies=[operator]
)
def add_car(body: CarCreate, services: ServicesDep) -> CarView:
    return services.cars.add(body.model, body.year)


@router.get("/cars", response_model=list[CarOut], dependencies=[viewer])
def list_cars(
    services: ServicesDep,
    status: CarStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[CarView]:
    """All cars by physical status. For cars that can be rented, use /cars/available."""
    return services.cars.list_cars(status, limit, offset)


@router.get("/cars/available", response_model=list[CarOut], dependencies=[viewer])
def available_cars(
    services: ServicesDep,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Limit = 100,
) -> list[CarView]:
    """Without dates: cars that can be handed over now. With dates: cars free for all of them."""
    if start_date is None and end_date is None:
        return services.fleet.rentable_now(limit)
    if start_date is None or end_date is None:
        raise InvalidInputError("Send both start_date and end_date, or neither.")
    return services.fleet.free_for(start_date, end_date, limit)


@router.get("/cars/{car_id}", response_model=CarOut, dependencies=[viewer])
def get_car(car_id: int, services: ServicesDep) -> CarView:
    return services.cars.get(car_id)


@router.patch("/cars/{car_id}", response_model=CarUpdated, dependencies=[operator])
def update_car(car_id: int, body: CarUpdate, services: ServicesDep) -> dict[str, object]:
    """Edit details, or move the car in and out of maintenance.

    The response lists bookings that the car's maintenance puts at risk.
    """
    sent_as_null = "maintenance_until" in body.model_fields_set and body.maintenance_until is None
    changes = CarChanges(
        model=body.model,
        year=body.year,
        status=body.status,
        maintenance_until=body.maintenance_until,
        clear_maintenance_until=sent_as_null,
    )
    car, at_risk = services.cars.update(car_id, changes)
    return {"car": car, "bookings_at_risk": at_risk}


@router.delete("/cars/{car_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[admin])
def delete_car(car_id: int, services: ServicesDep) -> None:
    """Final. Refused while the car is rented or booked."""
    services.cars.delete(car_id)


@router.get("/fleet/statistics", response_model=FleetStatisticsOut, dependencies=[viewer])
def fleet_statistics(services: ServicesDep) -> FleetStatistics:
    return services.fleet.statistics()
