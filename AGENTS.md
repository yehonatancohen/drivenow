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
- **Rental states:** booked -> active (picked up) -> returned. A booking can also become cancelled, or
  expired (never picked up and its dates passed). Derived, never stored.
- **Open rental:** booked or active. **Overdue:** active, and today is after `end_date`.
- `cars.status` is where the car is **now**. "Free for dates" and "rentable now" are queries with one shared
  definition (`PLAN.md` 7.3). Status `available` alone does not mean rentable.
- **Today** comes from the `Clock`, in the business time zone. Never call `date.today()`.
- **Booking at risk:** a booking starting soon whose car is late or still in maintenance (`PLAN.md` 7.9).
- **Roles:** `viewer` sees cars and totals; `operator` also sees and manages rentals and manages cars;
  `admin` also deletes cars. The same limits apply through the assistant.

## Business rules

| ID   | Rule                                                                                  |
|------|---------------------------------------------------------------------------------------|
| BR-1 | A car has at most one active rental at a time.                                        |
| BR-2 | A car in `maintenance` cannot be rented.                                              |
| BR-3 | Rental dates are validated; invalid ranges (end before start, etc.) are rejected.     |
| BR-4 | Concurrent requests to rent the same car must never produce overlapping rentals or an inconsistent car status. |
| BR-5 | A car that is out or has open bookings cannot be deleted. Deletion keeps rental history and cannot be undone. |
| BR-6 | Two open rentals of the same car never cover the same dates (bookings included).       |

## Do not break these

- Rules on concurrent requests are enforced **in the database**. A check in Python alone is not enough.
- Lock or update the **car row first**, then the rental. Same order everywhere, or deadlocks return.
- Every status change carries its condition in the `UPDATE` itself. Only pickup and return touch `in_use`.
- Services own the transaction. Repositories never commit.
- A deleted car is final. No restore, no updates.
- The model never gets database access or SQL. Tools call `services/`, and the backend checks the
  employee's role before each tool runs.
- The assistant never states a fact without a successful tool result. Any other reply is replaced,
  greetings included.
- No customer names in tool results. No customer names, API keys or secrets in logs, including inside
  database error messages.

## Stack and conventions

- Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL, `pytest`.
- Layers: `api/` -> `services/` -> `repositories/` -> `models/`. `ai/` calls only `services/`.
- Type hints everywhere. Concurrency tests run against PostgreSQL, never SQLite.
- Config from environment variables; secrets never committed (`.env.example` only).
- Small commits with clear messages, on a feature branch.

## Commands

- Run everything: `docker compose up --build`. Tests: `docker compose run --rm --build tests`, or `pytest`.
- Before a commit: `ruff format . && ruff check . && mypy && pytest`.
- After changing the model, the prompt or a tool: `python -m evals.run` (needs `LLM_API_KEY`).
- Schema change: edit the model, then add a migration in `migrations/versions/`.
