"""Demo data: a small fleet that shows every interesting situation.

Written directly to the tables, because the services rightly refuse to create a rental that is
already late. The database rules still apply.
"""

from datetime import UTC, date, datetime, time, timedelta

from app.clock import Clock
from app.db import SessionFactory, transaction
from app.models import Car, CarStatus, Employee, Rental, Role
from app.repositories.employees import EmployeeRepository
from app.services.employees import hash_api_key

# Public on purpose. They exist only where demo data was switched on.
DEMO_KEYS = {
    Role.VIEWER: "demo-viewer-key",
    Role.OPERATOR: "demo-operator-key",
    Role.ADMIN: "demo-admin-key",
}


def seed_demo_data(sessions: SessionFactory, clock: Clock) -> bool:
    """Fill an empty database. Does nothing, and returns False, if it was filled before."""
    today = clock.today()

    def day(offset: int) -> date:
        return today + timedelta(days=offset)

    def moment(offset: int) -> datetime:
        return datetime.combine(day(offset), time(9), UTC)

    with transaction(sessions) as session:
        if EmployeeRepository(session).count():
            return False

        for role, key in DEMO_KEYS.items():
            session.add(Employee(name=f"Demo {role}", role=role, api_key_hash=hash_api_key(key)))

        free, maintenance, in_use = (
            CarStatus.AVAILABLE,
            CarStatus.MAINTENANCE,
            CarStatus.IN_USE,
        )
        cars = [
            Car(model="Mazda 3", year=2022, status=free),
            Car(model="Toyota Corolla", year=2023, status=free),
            Car(model="Kia Niro", year=2024, status=free),
            Car(model="Hyundai i20", year=2021, status=free),
            Car(model="Skoda Octavia", year=2022, status=free),
            Car(model="Hyundai Tucson", year=2023, status=in_use),
            Car(model="Kia Picanto", year=2020, status=in_use),
            Car(model="Toyota Yaris", year=2022, status=in_use),
            Car(model="Seat Leon", year=2021, status=maintenance, maintenance_until=day(5)),
            Car(model="Renault Clio", year=2019, status=maintenance),
        ]
        # One at a time, so that IDs follow the order above.
        for car in cars:
            session.add(car)
            session.flush()

        def rental(car_number: int, customer: str, start: int, end: int, **stamps: int) -> Rental:
            return Rental(
                car_id=cars[car_number - 1].id,
                customer_name=customer,
                start_date=day(start),
                end_date=day(end),
                **{name: moment(offset) for name, offset in stamps.items()},
            )

        rentals = [
            # Reserved for today: on the lot, but not rentable now.
            rental(5, "Noa Peretz", 0, 3),
            # A normal future booking.
            rental(1, "Amir Cohen", 10, 14),
            # Ongoing and on time.
            rental(6, "Dana Levi", -2, 4, picked_up_at=-2),
            rental(8, "Yossi Mizrahi", -1, 6, picked_up_at=-1),
            # Three days late, and the next customer arrives tomorrow.
            rental(7, "Omer Katz", -8, -3, picked_up_at=-8),
            rental(7, "Maya Friedman", 1, 4),
            # Starts before the car is expected back from maintenance.
            rental(9, "Tal Shani", 3, 6),
            # History: returned, cancelled, and a customer who never came.
            rental(2, "Rina Golan", -20, -15, picked_up_at=-20, returned_at=-15),
            rental(3, "Eli Baron", -5, -1, cancelled_at=-6),
            rental(4, "Gil Avrahami", -6, -4),
        ]
        for item in rentals:
            session.add(item)
            session.flush()
    return True
