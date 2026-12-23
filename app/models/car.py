from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CarStatus(StrEnum):
    """Where the car is right now. It does not say whether the car is reserved."""

    AVAILABLE = "available"
    IN_USE = "in_use"
    MAINTENANCE = "maintenance"


class Car(Base):
    __tablename__ = "cars"
    __table_args__ = (
        CheckConstraint(
            "status IN ('available', 'in_use', 'maintenance')", name="car_status_is_known"
        ),
        CheckConstraint(
            "status = 'maintenance' OR maintenance_until IS NULL",
            name="maintenance_date_only_in_maintenance",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(String(100))
    year: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default=CarStatus.AVAILABLE)
    maintenance_until: Mapped[date | None]
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
