from collections.abc import Sequence
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import ColumnElement, Row, func, or_, select, update
from sqlalchemy.orm import Session

from app.models import Car, Rental
from app.repositories import conditions


class RentalState(StrEnum):
    BOOKED = "booked"
    ACTIVE = "active"
    RETURNED = "returned"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class RentalRepository:
    """Reads and writes rentals. Never commits: the service owns the transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, rental: Rental) -> None:
        self._session.add(rental)
        self._session.flush()

    def get(self, rental_id: int) -> Rental | None:
        """Always reads current values, also when the rental was read before a lock."""
        return self._session.scalar(
            select(Rental).where(Rental.id == rental_id).execution_options(populate_existing=True)
        )

    def car_id_of(self, rental_id: int) -> int | None:
        """Which car to lock before touching the rental. A rental never moves to another car."""
        return self._session.scalar(select(Rental.car_id).where(Rental.id == rental_id))

    def list_with_cars(
        self,
        today: date,
        state: RentalState | None,
        car_id: int | None,
        limit: int | None,
        offset: int = 0,
    ) -> Sequence[Row[Rental, Car]]:
        query = select(Rental, Car).join(Car, Car.id == Rental.car_id).order_by(Rental.id)
        if state is not None:
            query = query.where(self._has_state(state, today))
        if car_id is not None:
            query = query.where(Rental.car_id == car_id)
        return self._session.execute(query.limit(limit).offset(offset)).all()

    def has_open(self, car_id: int, today: date) -> bool:
        query = select(Rental.id).where(Rental.car_id == car_id, conditions.is_open(today)).limit(1)
        return self._session.scalar(query) is not None

    def at_risk(
        self, today: date, starting_by: date | None, car_id: int | None, limit: int | None
    ) -> Sequence[Row[Rental, Car, bool]]:
        """Bookings whose car is late or stuck in maintenance. The last value is True when late."""
        late = conditions.has_overdue_rental(today)
        query = (
            select(Rental, Car, late)
            .join(Car, Car.id == Rental.car_id)
            .where(
                conditions.is_booked(today),
                or_(late, conditions.is_held_by_maintenance(Rental.start_date, today)),
            )
            .order_by(Rental.start_date, Rental.id)
        )
        if starting_by is not None:
            query = query.where(Rental.start_date <= starting_by)
        if car_id is not None:
            query = query.where(Rental.car_id == car_id)
        return self._session.execute(query.limit(limit)).all()

    def mark_picked_up(self, rental_id: int, now: datetime) -> bool:
        return self._stamp(
            rental_id,
            {"picked_up_at": now},
            Rental.picked_up_at.is_(None),
            Rental.cancelled_at.is_(None),
        )

    def mark_returned(self, rental_id: int, now: datetime) -> bool:
        return self._stamp(rental_id, {"returned_at": now}, conditions.is_active())

    def mark_cancelled(self, rental_id: int, now: datetime) -> bool:
        return self._stamp(
            rental_id,
            {"cancelled_at": now},
            Rental.picked_up_at.is_(None),
            Rental.cancelled_at.is_(None),
        )

    def set_end_date(self, rental_id: int, end_date: date) -> bool:
        return self._stamp(
            rental_id,
            {"end_date": end_date},
            Rental.returned_at.is_(None),
            Rental.cancelled_at.is_(None),
        )

    def count_active(self) -> int:
        return self._count(conditions.is_active())

    def count_overdue(self, today: date) -> int:
        return self._count(conditions.is_overdue(today))

    def count_booked(self, today: date) -> int:
        return self._count(conditions.is_booked(today))

    def _count(self, condition: ColumnElement[bool]) -> int:
        return self._session.scalar(select(func.count()).select_from(Rental).where(condition)) or 0

    def _stamp(
        self, rental_id: int, values: dict[str, date | datetime], *still: ColumnElement[bool]
    ) -> bool:
        """Update the rental only while the given conditions still hold."""
        changed = self._session.execute(
            update(Rental).where(Rental.id == rental_id, *still).values(values).returning(Rental.id)
        )
        return changed.first() is not None

    @staticmethod
    def _has_state(state: RentalState, today: date) -> ColumnElement[bool]:
        return {
            RentalState.BOOKED: conditions.is_booked(today),
            RentalState.ACTIVE: conditions.is_active(),
            RentalState.RETURNED: Rental.returned_at.is_not(None),
            RentalState.CANCELLED: Rental.cancelled_at.is_not(None),
            RentalState.EXPIRED: conditions.is_expired(today),
        }[state]
