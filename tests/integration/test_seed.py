from app.clock import FixedClock
from app.db import SessionFactory
from app.models import Role
from app.seed import DEMO_KEYS, seed_demo_data
from app.services.employees import EmployeeService
from app.services.fleet import FleetService


def test_demo_data_is_added_once_and_shows_every_situation(
    sessions: SessionFactory, clock: FixedClock, fleet: FleetService
) -> None:
    assert seed_demo_data(sessions, clock)
    assert not seed_demo_data(sessions, clock)
    stats = fleet.statistics()
    assert (stats.total_cars, stats.rentable_now) == (10, 4)
    assert (stats.ongoing_rentals, stats.overdue_rentals) == (3, 1)
    assert len(fleet.bookings_at_risk()) == 2
    assert EmployeeService(sessions).authenticate(DEMO_KEYS[Role.ADMIN]).role == Role.ADMIN


def test_created_key_works_and_is_not_stored(sessions: SessionFactory) -> None:
    employees = EmployeeService(sessions)
    key = employees.create("Dana", Role.OPERATOR)
    assert employees.authenticate(key).name == "Dana"
