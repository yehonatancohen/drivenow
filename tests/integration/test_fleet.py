import pytest

from app.db import SessionFactory
from app.models import CarStatus
from app.repositories.rentals import RentalRepository
from app.services.fleet import FleetService
from app.services.rentals import RentalService
from app.services.views import RiskReason
from tests.factories import TODAY, add_car, add_late_car, add_rental, jan


def test_a_car_reserved_for_today_is_not_rentable_now(
    sessions: SessionFactory, fleet: FleetService
) -> None:
    free, reserved_today, reserved_later = (add_car(sessions) for _ in range(3))
    add_rental(sessions, reserved_today, TODAY, jan(18))
    add_rental(sessions, reserved_later, jan(20), jan(22))
    add_car(sessions, CarStatus.MAINTENANCE)
    add_late_car(sessions)
    assert [car.id for car in fleet.rentable_now()] == [free, reserved_later]


def test_every_car_offered_can_really_be_booked(
    sessions: SessionFactory, fleet: FleetService, rentals: RentalService
) -> None:
    """The search and the booking share one definition of free."""
    add_rental(sessions, add_car(sessions), jan(19), jan(21))
    add_car(sessions, CarStatus.MAINTENANCE, jan(19))
    add_car(sessions, CarStatus.MAINTENANCE, jan(20))
    add_car(sessions, CarStatus.MAINTENANCE)
    add_late_car(sessions)
    add_car(sessions)
    offered = [car.id for car in fleet.free_for(jan(20), jan(23))]
    assert offered == [2, 3, 6]
    for car_id in offered:
        rentals.book(car_id, "Dana", jan(20), jan(23))


def test_statistics(sessions: SessionFactory, fleet: FleetService) -> None:
    add_rental(sessions, add_car(sessions), TODAY, jan(18))
    add_car(sessions)
    add_car(sessions, CarStatus.MAINTENANCE)
    add_late_car(sessions)
    stats = fleet.statistics()
    assert stats.total_cars == 4
    assert stats.cars_by_status == {
        CarStatus.AVAILABLE: 2,
        CarStatus.IN_USE: 1,
        CarStatus.MAINTENANCE: 1,
    }
    assert (stats.rentable_now, stats.ongoing_rentals) == (1, 1)
    assert (stats.overdue_rentals, stats.upcoming_bookings) == (1, 1)


def test_statistics_describe_one_moment(
    sessions: SessionFactory,
    fleet: FleetService,
    rentals: RentalService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A car is rented out between two of the queries."""
    car_id = add_car(sessions)
    count_active = RentalRepository.count_active

    def rent_first(repository: RentalRepository) -> int:
        rentals.rent_now(car_id, "Dana", jan(18))
        return count_active(repository)

    monkeypatch.setattr(RentalRepository, "count_active", rent_first)
    stats = fleet.statistics()
    assert stats.cars_by_status[CarStatus.IN_USE] == stats.ongoing_rentals == 0


def test_bookings_at_risk(sessions: SessionFactory, fleet: FleetService) -> None:
    late = add_late_car(sessions)
    broken = add_car(sessions, CarStatus.MAINTENANCE, jan(19))
    fine = add_car(sessions)
    spare = add_car(sessions)
    blocked_by_late = add_rental(sessions, late, jan(16), jan(18))
    blocked_by_maintenance = add_rental(sessions, broken, jan(18), jan(20))
    add_rental(sessions, broken, jan(20), jan(21))
    add_rental(sessions, fine, jan(16), jan(20))
    add_rental(sessions, late, jan(28), jan(30))

    risks = fleet.bookings_at_risk(days_ahead=7)

    assert [(risk.rental_id, risk.reason) for risk in risks] == [
        (blocked_by_late, RiskReason.CAR_IS_LATE),
        (blocked_by_maintenance, RiskReason.CAR_IN_MAINTENANCE),
    ]
    assert [car.id for car in risks[0].replacement_cars] == [spare]
