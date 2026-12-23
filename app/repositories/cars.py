from collections.abc import Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session

from app.models import Car, CarStatus
from app.repositories.conditions import is_free_for


class CarRepository:
    """Reads and writes cars. Never commits: the service owns the transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, car: Car) -> None:
        self._session.add(car)
        self._session.flush()

    def get(self, car_id: int) -> Car | None:
        return self._session.scalar(select(Car).where(Car.id == car_id, Car.deleted_at.is_(None)))

    def lock(self, car_id: int) -> Car | None:
        """Read the car and make other writers of the same car wait until this transaction ends."""
        return self._session.scalar(
            select(Car)
            .where(Car.id == car_id, Car.deleted_at.is_(None))
            .with_for_update()
            # Without this the session could return the values it read before waiting.
            .execution_options(populate_existing=True)
        )

    def list_all(self, status: CarStatus | None, limit: int | None, offset: int) -> Sequence[Car]:
        query = select(Car).where(Car.deleted_at.is_(None)).order_by(Car.id)
        if status is not None:
            query = query.where(Car.status == status)
        return self._session.scalars(query.limit(limit).offset(offset)).all()

    def change_status(
        self,
        car_id: int,
        expected: CarStatus,
        new: CarStatus,
        maintenance_until: date | None = None,
    ) -> bool:
        """Change the status only if it is still the expected one. Check and write are atomic."""
        changed = self._session.execute(
            update(Car)
            .where(Car.id == car_id, Car.status == expected, Car.deleted_at.is_(None))
            .values(status=new, maintenance_until=maintenance_until)
            .returning(Car.id)
        )
        return changed.first() is not None

    def mark_deleted(self, car_id: int, now: datetime) -> None:
        self._session.execute(update(Car).where(Car.id == car_id).values(deleted_at=now))

    def is_free_for(
        self, car_id: int, start: date, end: date, today: date, ignore_rental_id: int | None = None
    ) -> bool:
        free = is_free_for(start, end, today, ignore_rental_id)
        return self._session.scalar(select(Car.id).where(Car.id == car_id, free)) is not None

    def free_for(self, start: date, end: date, today: date, limit: int | None) -> Sequence[Car]:
        query = select(Car).where(is_free_for(start, end, today)).order_by(Car.id).limit(limit)
        return self._session.scalars(query).all()

    def rentable_now(self, today: date, limit: int | None) -> Sequence[Car]:
        query = select(Car).where(self._rentable_now(today)).order_by(Car.id).limit(limit)
        return self._session.scalars(query).all()

    def count_rentable_now(self, today: date) -> int:
        return self._count(self._rentable_now(today))

    def count_by_status(self) -> dict[CarStatus, int]:
        rows = self._session.execute(
            select(Car.status, func.count()).where(Car.deleted_at.is_(None)).group_by(Car.status)
        )
        counts = {CarStatus(status): count for status, count in rows}
        return {status: counts.get(status, 0) for status in CarStatus}

    def _count(self, condition: ColumnElement[bool]) -> int:
        return self._session.scalar(select(func.count()).select_from(Car).where(condition)) or 0

    @staticmethod
    def _rentable_now(today: date) -> ColumnElement[bool]:
        """On the lot, and not reserved for today."""
        tomorrow = today + timedelta(days=1)
        return (Car.status == CarStatus.AVAILABLE) & is_free_for(today, tomorrow, today)
