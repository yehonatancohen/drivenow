# DriveNow — project context

DriveNow is a car rental company with its own fleet. This service is its **internal system**: employees
manage vehicles and rentals, see each vehicle's status, and ask an AI assistant about the fleet in plain
language. It is not customer-facing.

Current work, design decisions and their reasons: `PLAN.md`. Read it before building or changing the design.

## Domain

- **Car:** model, year, status (`available`, `in_use`, `maintenance`), optional `maintenance_until`,
  `deleted_at`.
- **Rental:** car, customer name, `start_date`, `end_date` (planned return, exclusive), `picked_up_at`,
  `returned_at`, `cancelled_at`.
- **Rental states:** booked -> active (picked up) -> returned, or booked -> cancelled. Derived from the
  timestamps, never stored separately.
- **Open rental:** not returned and not cancelled. **Overdue:** picked up, not returned, `end_date` passed.
- `cars.status` is the car's state **now**. Availability on given dates is a query on rentals.
- **Booking at risk:** a booking starting soon whose car is late or still in maintenance (`PLAN.md` 7.9).
- **Roles:** `viewer` reads and asks the assistant; `operator` also manages cars and rentals; `admin` also
  deletes cars.

## Business rules

| ID   | Rule                                                                                  |
|------|---------------------------------------------------------------------------------------|
| BR-1 | A car has at most one active rental at a time.                                        |
| BR-2 | A car in `maintenance` cannot be rented.                                              |
| BR-3 | Rental dates are validated; invalid ranges (end before start, etc.) are rejected.     |
| BR-4 | Concurrent requests to rent the same car must never produce overlapping rentals or an inconsistent car status. The design must explain how. |
| BR-5 | A car that is out or has open bookings cannot be deleted. Deletion keeps rental history and cannot be undone. |
| BR-6 | Two open rentals of the same car never cover the same dates (bookings included).       |

## Do not break these

- Rules on concurrent requests are enforced **in the database**. A check in Python alone is not enough.
- Lock or update the **car row first**, then the rental. Same order everywhere, or deadlocks return.
- Every status change carries its condition in the `UPDATE` itself.
- A deleted car is final. No restore, no updates.
- The model never gets database access or SQL. Tools call `services/`, and the backend checks the
  employee's role before each tool runs.
- No customer names, API keys or secrets in logs.

## Stack and conventions

- Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL, `pytest`.
- Layers: `api/` -> `services/` -> `repositories/` -> `models/`. `ai/` calls only `services/`.
- Type hints everywhere. Concurrency tests run against PostgreSQL, never SQLite.
- Config from environment variables; secrets never committed (`.env.example` only).
- Small commits with clear messages, on a feature branch.
