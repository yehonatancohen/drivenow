from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Rental(Base):
    """A booking and, once the car is picked up, the rental itself."""

    __tablename__ = "rentals"

    id: Mapped[int] = mapped_column(primary_key=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id"), index=True)
    customer_name: Mapped[str] = mapped_column(String(100))
    start_date: Mapped[date]
    # Planned return. The car can be booked again from this day.
    end_date: Mapped[date]
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # An empty date range overlaps nothing, so it would slip past no_overlapping_rentals.
        CheckConstraint("end_date > start_date", name="rental_ends_after_start"),
        CheckConstraint(
            "returned_at IS NULL OR picked_up_at IS NOT NULL", name="return_requires_pickup"
        ),
        CheckConstraint(
            "cancelled_at IS NULL OR picked_up_at IS NULL", name="cancelled_was_never_picked_up"
        ),
        # Two open rentals of one car never share a date.
        ExcludeConstraint(
            ("car_id", "="),
            (func.daterange(text("start_date"), text("end_date"), text("'[)'")), "&&"),
            where=text("returned_at IS NULL AND cancelled_at IS NULL"),
            using="gist",
            name="no_overlapping_rentals",
        ),
        # A car is with one customer at a time, even when a return is late.
        Index(
            "one_active_rental",
            "car_id",
            unique=True,
            postgresql_where=text("picked_up_at IS NOT NULL AND returned_at IS NULL"),
        ),
    )
