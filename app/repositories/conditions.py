"""Shared definitions of rental states, written once as SQL conditions.

The API, the assistant and the replacement suggestions all use these, so they cannot disagree.
"""

from datetime import date

from sqlalchemy import ColumnElement, and_, exists, or_
from sqlalchemy.orm import InstrumentedAttribute

from app.models import Car, CarStatus, Rental


def is_active() -> ColumnElement[bool]:
    """The customer has the car."""
    return and_(Rental.picked_up_at.is_not(None), Rental.returned_at.is_(None))


def is_overdue(today: date) -> ColumnElement[bool]:
    """The customer has the car and the planned return day has passed."""
    return and_(is_active(), Rental.end_date < today)


def is_booked(today: date) -> ColumnElement[bool]:
    """Waiting for pickup. Once all its dates have passed, the booking is expired."""
    return and_(
        Rental.picked_up_at.is_(None), Rental.cancelled_at.is_(None), Rental.end_date > today
    )


def is_expired(today: date) -> ColumnElement[bool]:
    """The customer never came and the dates have passed."""
    return and_(
        Rental.picked_up_at.is_(None), Rental.cancelled_at.is_(None), Rental.end_date <= today
    )


def is_open(today: date) -> ColumnElement[bool]:
    return or_(is_active(), is_booked(today))


def _car_has(condition: ColumnElement[bool]) -> ColumnElement[bool]:
    """The car has some rental like this. Works also inside a query that itself lists rentals."""
    return exists().where(Rental.car_id == Car.id, condition).correlate(Car)


def has_overdue_rental(today: date) -> ColumnElement[bool]:
    return _car_has(is_overdue(today))


def is_held_by_maintenance(
    start: date | ColumnElement[date] | InstrumentedAttribute[date], today: date
) -> ColumnElement[bool]:
    """In maintenance, and not expected back by the start date.

    An estimate that is missing or has already passed says nothing about when the car returns.
    """
    return and_(
        Car.status == CarStatus.MAINTENANCE,
        or_(
            Car.maintenance_until.is_(None),
            Car.maintenance_until > start,
            Car.maintenance_until < today,
        ),
    )


def is_free_for(
    start: date, end: date, today: date, ignore_rental_id: int | None = None
) -> ColumnElement[bool]:
    """The car can be promised to a customer from start until end."""
    overlapping = and_(is_open(today), Rental.start_date < end, Rental.end_date > start)
    if ignore_rental_id is not None:
        overlapping = and_(overlapping, Rental.id != ignore_rental_id)
    return and_(
        Car.deleted_at.is_(None),
        ~is_held_by_maintenance(start, today),
        ~_car_has(overlapping),
        ~has_overdue_rental(today),
    )
