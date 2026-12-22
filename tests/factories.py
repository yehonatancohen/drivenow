"""Builds situations the services refuse to create, such as a rental that is already late."""

from datetime import UTC, date, datetime

from app.db import SessionFactory
from app.models import Car, CarStatus, Rental

TODAY = date(2027, 1, 15)


def jan(day: int) -> date:
    return date(2027, 1, day)


def add_car(
    sessions: SessionFactory,
    status: CarStatus = CarStatus.AVAILABLE,
    maintenance_until: date | None = None,
    model: str = "Mazda 3",
) -> int:
    with sessions.begin() as session:
        car = Car(model=model, year=2022, status=status, maintenance_until=maintenance_until)
        session.add(car)
        session.flush()
        return car.id


def add_rental(
    sessions: SessionFactory, car_id: int, start: date, end: date, picked_up: bool = False
) -> int:
    with sessions.begin() as session:
        rental = Rental(
            car_id=car_id,
            customer_name="Dana Levi",
            start_date=start,
            end_date=end,
            picked_up_at=datetime.combine(start, datetime.min.time(), UTC) if picked_up else None,
        )
        session.add(rental)
        session.flush()
        return rental.id


def add_late_car(sessions: SessionFactory) -> int:
    """A car that was due back three days ago."""
    car_id = add_car(sessions, CarStatus.IN_USE)
    add_rental(sessions, car_id, jan(8), jan(12), picked_up=True)
    return car_id
