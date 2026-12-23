"""Rules the database enforces on its own, whatever the application code does."""

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.db import SessionFactory
from tests.conftest import alembic_config

CAR = "INSERT INTO cars (id, model, year, status) VALUES (1, 'Mazda 3', 2022, 'available')"


def rental(start: str, end: str, **timestamps: str) -> str:
    columns = "".join(f", {name}" for name in timestamps)
    values = "".join(f", '{value}'" for value in timestamps.values())
    return (
        f"INSERT INTO rentals (car_id, customer_name, start_date, end_date{columns}) "
        f"VALUES (1, 'Dana', '{start}', '{end}'{values})"
    )


def run(sessions: SessionFactory, *statements: str) -> None:
    with sessions.begin() as session:
        for statement in statements:
            session.execute(text(statement))


def assert_rejected(sessions: SessionFactory, rule: str, statement: str) -> None:
    with pytest.raises(IntegrityError) as error:
        run(sessions, statement)
    assert rule in str(error.value)


def test_models_match_the_migration(engine: Engine) -> None:
    command.check(alembic_config())


def test_overlapping_bookings_are_rejected(sessions: SessionFactory) -> None:
    run(sessions, CAR, rental("2027-02-01", "2027-02-05"))
    assert_rejected(sessions, "no_overlapping_rentals", rental("2027-02-04", "2027-02-08"))


def test_a_car_can_be_booked_from_the_day_it_is_due_back(sessions: SessionFactory) -> None:
    run(sessions, CAR, rental("2027-02-01", "2027-02-05"), rental("2027-02-05", "2027-02-08"))


def test_empty_date_range_cannot_slip_past_the_overlap_rule(sessions: SessionFactory) -> None:
    run(sessions, CAR, rental("2027-02-01", "2027-02-05"))
    assert_rejected(sessions, "rental_ends_after_start", rental("2027-02-03", "2027-02-03"))


def test_a_late_car_cannot_be_handed_to_a_second_customer(sessions: SessionFactory) -> None:
    """The dates do not overlap, so only the partial unique index catches this."""
    run(sessions, CAR, rental("2027-01-01", "2027-01-05", picked_up_at="2027-01-01"))
    assert_rejected(
        sessions, "one_active_rental", rental("2027-01-10", "2027-01-12", picked_up_at="2027-01-10")
    )


@pytest.mark.parametrize(
    ("rule", "timestamps"),
    [
        ("return_requires_pickup", {"returned_at": "2027-02-02"}),
        (
            "cancelled_was_never_picked_up",
            {"picked_up_at": "2027-02-01", "cancelled_at": "2027-02-02"},
        ),
    ],
)
def test_impossible_rentals_are_rejected(
    sessions: SessionFactory, rule: str, timestamps: dict[str, str]
) -> None:
    run(sessions, CAR)
    assert_rejected(sessions, rule, rental("2027-02-01", "2027-02-05", **timestamps))


def test_maintenance_date_requires_maintenance(sessions: SessionFactory) -> None:
    run(sessions, CAR)
    assert_rejected(
        sessions,
        "maintenance_date_only_in_maintenance",
        "UPDATE cars SET maintenance_until = '2027-02-01'",
    )


@pytest.mark.parametrize("change", ["deleted_at = NULL", "status = 'maintenance'"])
def test_a_deleted_car_cannot_be_brought_back(sessions: SessionFactory, change: str) -> None:
    run(sessions, CAR, "UPDATE cars SET deleted_at = now()")
    assert_rejected(sessions, "is deleted and cannot be changed", f"UPDATE cars SET {change}")
