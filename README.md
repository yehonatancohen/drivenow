# DriveNow

Internal service for a car rental company. Employees manage cars and rentals over a REST API, and ask an AI
assistant about the fleet in plain language.

- [Quick start](#quick-start)
- [A five-minute tour](#a-five-minute-tour)
- [API](#api)
- [Architecture](#architecture)
- [Business rules](#business-rules)
- [Concurrent requests](#concurrent-requests)
- [AI assistant](#ai-assistant)
- [Logs and metrics](#logs-and-metrics)
- [Tests and evaluation](#tests-and-evaluation)
- [Design decisions](#design-decisions)
- [Known limitations](#known-limitations)
- [What would change with growth](#what-would-change-with-growth)

## Quick start

```bash
docker compose up --build
```

This starts PostgreSQL, applies the migrations, adds demo data and serves the API on
<http://localhost:8000>. Open <http://localhost:8000/docs>, press **Authorize** and enter one of the demo keys:

| Key | Role | May do |
|-----|------|--------|
| `demo-viewer-key` | viewer | See cars and fleet totals, ask the assistant about them |
| `demo-operator-key` | operator | Also see and manage rentals, and manage cars |
| `demo-admin-key` | admin | Also delete cars |

These keys are public. For real use set `SEED_DEMO_DATA=false` in `.env` **before the first start**. Turning it off later
does not remove keys that already exist.

The assistant needs a key for a model provider. Without one everything else works, and `/ai/ask` answers 503.

```bash
cp .env.example .env    # then set LLM_API_KEY, and run docker compose up again
```

<details>
<summary>Running without Docker for the application</summary>

Requires Python 3.12 or later.

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
python -m app.cli seed
uvicorn app.main:create_app --factory --no-access-log
```

</details>

Create a real employee key (shown once, stored only as a hash):

```bash
docker compose exec app python -m app.cli create-employee --name "Dana" --role operator
```

## A five-minute tour

The demo data contains each interesting situation. The commands are for bash; on Windows use Git Bash or the
`/docs` page.

```bash
KEY="X-API-Key: demo-admin-key"; JSON="Content-Type: application/json"; URL=http://localhost:8000

# 5 cars have the status "available", but only 4 can be rented: one is reserved for today.
curl -s -H "$KEY" $URL/fleet/statistics

# The Kia Picanto is late and its next customer arrives tomorrow. Replacement cars are suggested.
curl -s -H "$KEY" $URL/bookings/at-risk

# The customer who reserved car 5 for today arrives. A second pickup is refused with 409.
curl -s -X POST -H "$KEY" $URL/rentals/1/pickup
curl -s -X POST -H "$KEY" $URL/rentals/1/pickup

# Car 1 breaks down. The response lists the future booking this puts at risk.
curl -s -X PATCH -H "$KEY" -H "$JSON" -d '{"status": "maintenance"}' $URL/cars/1

# It has a booking, so it cannot be deleted.
curl -s -X DELETE -H "$KEY" $URL/cars/1

# A viewer may not see rentals, directly or through the assistant.
curl -s -H "X-API-Key: demo-viewer-key" $URL/rentals

# Needs LLM_API_KEY.
curl -s -H "$KEY" -H "$JSON" -d '{"question": "Which bookings might not get their car, and why?"}' $URL/ai/ask
```

## API

Every request needs an `X-API-Key` header, except `/health` and `/metrics`. Full schemas are in `/docs`.

| Method and path | Role | What it does |
|---|---|---|
| `POST /cars` | operator | Add a car |
| `GET /cars?status=` | viewer | List cars by physical status |
| `GET /cars/available?start_date=&end_date=` | viewer | Cars that can be rented now, or are free for given dates |
| `GET /cars/{id}` | viewer | One car |
| `PATCH /cars/{id}` | operator | Edit details, move in and out of maintenance |
| `DELETE /cars/{id}` | admin | Delete for good |
| `GET /fleet/statistics` | viewer | Totals |
| `POST /rentals` | operator | Rent now: starts today, the car leaves |
| `POST /bookings` | operator | Reserve for given dates |
| `GET /bookings/at-risk?days_ahead=` | operator | Bookings whose car may not be there |
| `GET /rentals?state=&car_id=`, `GET /rentals/{id}` | operator | See rentals |
| `POST /rentals/{id}/pickup` | operator | The customer takes a booked car |
| `POST /rentals/{id}/return` | operator | End the rental |
| `POST /rentals/{id}/extend` | operator | Move the planned return later |
| `POST /rentals/{id}/cancel` | operator | Cancel before pickup |
| `POST /ai/ask` | viewer | Ask the assistant |
| `GET /health`, `GET /metrics` | open | For monitoring |

Errors look like `{"detail": "The car is not free for these dates."}` with these codes: 401 unknown key, 403 role
not enough, 404 not found, 409 not possible in the current state, 422 invalid input, 429 too many questions,
503 database or assistant not available.

<details>
<summary>Example: rent a car now</summary>

```http
POST /rentals
{"car_id": 1, "customer_name": "Dana Levi", "end_date": "2027-01-18"}
```

```json
201 Created
{
  "id": 11, "car_id": 1, "car_model": "Mazda 3", "customer_name": "Dana Levi",
  "start_date": "2027-01-15", "end_date": "2027-01-18",
  "state": "active", "is_overdue": false, "days_overdue": 0,
  "picked_up_at": "2027-01-15T10:00:00Z", "returned_at": null, "cancelled_at": null
}
```

</details>

<details>
<summary>Example: ask the assistant</summary>

```http
POST /ai/ask
{"question": "Which cars are currently under maintenance?"}
```

```json
200 OK
{
  "answer": "Two cars are in maintenance: a Seat Leon, expected back on 20 January, and a Renault Clio with no date.",
  "outcome": "answered",
  "sources": [{
    "tool": "get_vehicles_under_maintenance", "status": "ok", "arguments": {},
    "data": {"total": 2, "all_rows_included": true, "rows": [
      {"car_id": 9, "model": "Seat Leon", "year": 2021, "maintenance_until": "2027-01-20"},
      {"car_id": 10, "model": "Renault Clio", "year": 2019, "maintenance_until": null}]}
  }],
  "request_id": "82b64ecb6b184c3494dd0d2f07bc2252"
}
```

The wording varies between runs. `sources` is the data the answer is based on.

</details>

## Architecture

```mermaid
flowchart TD
    E[Employee] --> API["api/<br>HTTP, API keys, roles"]
    API --> S["services/<br>business rules, transactions"]
    API --> AI["ai/<br>conversation, tools, limits"]
    AI -->|"tools call"| S
    AI <-->|"LLMClient"| P[Model provider]
    S --> R["repositories/<br>queries"]
    R --> DB[(PostgreSQL<br>constraints)]
```

| Layer | Responsible for | Does not |
|---|---|---|
| `api/` | HTTP, input format, who may call what | Contain business rules |
| `services/` | Business rules. Each method is one transaction | Know about HTTP or the model |
| `repositories/` | Queries, locking, conditional updates | Commit |
| `models/` | Tables and constraints | |
| `ai/` | Talking to the model, running tools | Touch the database |

`app/main.py` builds the parts and connects them. Services receive the database and the clock from outside, so
tests replace them without patching.

```mermaid
erDiagram
    cars ||--o{ rentals : has
    cars {
        int id
        string model
        int year
        string status "available, in_use, maintenance"
        date maintenance_until "estimate, optional"
        timestamp deleted_at
    }
    rentals {
        int id
        int car_id
        string customer_name
        date start_date
        date end_date "planned return"
        timestamp picked_up_at
        timestamp returned_at
        timestamp cancelled_at
    }
    employees {
        int id
        string name
        string role
        string api_key_hash
    }
```

## Business rules

A booking holds dates. A pickup takes the car. They are separate because a real rental often starts days after
it was booked.

```mermaid
stateDiagram-v2
    [*] --> booked: book
    [*] --> active: rent now
    booked --> active: pickup
    booked --> cancelled: cancel
    booked --> expired: dates pass, nobody came
    active --> returned: return
```

The state is worked out from the timestamps and dates and is not stored, so it cannot contradict them.

**"Available" has three meanings**, and each has one definition that the API, the assistant and the replacement
suggestions share (`app/repositories/conditions.py`):

| Question | Answer |
|---|---|
| Where is the car? | `status` |
| Is it free for these dates? | No open rental overlaps, the car is not overdue, and maintenance is expected to end by then |
| Can I rent it out now? | Status is `available` **and** it is free for today |

Other rules:

- Employees move a car only between `available` and `maintenance`. Only pickup and return touch `in_use`.
- `end_date` is the planned return day, and the car can be booked again from that day. A rental is overdue from
  the day after.
- A car in maintenance can be booked only from its estimated end. With no estimate, or one that has passed, it
  cannot be booked. Pickup is refused for as long as it is in maintenance, whatever the estimate said.
- An overdue car cannot be promised to anyone, because nobody knows when it will be back.
- Deleting is final and is refused while the car is rented or booked. The row stays, so past rentals keep their
  car.
- Editing a car changes only the fields that were sent. `"maintenance_until": null` removes the estimate.
- An expired booking can still be cancelled. The database keeps its past dates until then, which can block extending a
  late rental.
- "Today" is the date in `BUSINESS_TIMEZONE`. Timestamps are stored in UTC.

## Concurrent requests

Two employees rent the same car in the same millisecond. Both requests read "available", and both write a
rental. A lock in Python would not help once there is more than one server process, so the protection is in the
database, which they all share.

**1. A lock for order.** Every change first locks the car's row (`SELECT ... FOR UPDATE`). The second request
waits, then reads the new state and is refused. Other cars are not affected. Every operation locks the car
before it touches the rental, so two requests cannot wait for each other.

**2. Constraints for certainty.** They hold even if some future code forgets the lock:

| Constraint | Prevents |
|---|---|
| `EXCLUDE USING gist (car_id WITH =, daterange(...) WITH &&)` | Two open rentals with a shared date |
| `CHECK (end_date > start_date)` | An empty range, which overlaps nothing and would slip past the rule above |
| `UNIQUE (car_id) WHERE` picked up and not returned | A second customer taking a car that is late. Its dates are over, so the first rule does not see it |
| `UPDATE ... WHERE status = 'available'` | A status change based on an outdated read |
| Trigger on deleted cars | Bringing a deleted car back |

What the constraints do **not** cover: booking a deleted car, or one in maintenance. Those involve two tables and
rely on the lock.

`tests/integration/test_concurrency.py` runs seven races on separate connections and checks the rows that remain.
An eighth test removes the lock on purpose and shows that the constraints still hold. If you delete the lock from
the code, the "ten customers" and "deletion against booking" tests fail.

## AI assistant

```mermaid
sequenceDiagram
    actor E as Employee
    participant A as Assistant
    participant M as Model
    participant T as Tools
    participant S as Services
    E->>A: question, with API key
    A->>A: check key and question limit
    A->>M: question, rules, tools this role may use
    M-->>A: please run get_available_cars
    A->>T: check name, role and arguments
    T->>S: read, in a short transaction
    S-->>T: result
    T-->>A: total and rows, no customer names
    A->>M: result
    M-->>A: text
    A->>A: did a tool return data, and are all numbers in it?
    A-->>E: answer and its sources
```

**The model runs nothing.** It can only ask for one of five tools, and the backend decides.

| Tool | Role | Returns |
|---|---|---|
| `get_available_cars` | viewer | Cars rentable now, or free for given dates |
| `get_vehicles_under_maintenance` | viewer | Cars in maintenance and expected dates |
| `get_vehicle_statistics` | viewer | Fleet totals |
| `get_ongoing_rentals` | operator | Cars with customers, overdue ones marked |
| `get_bookings_at_risk` | operator | **Business insight**, see below |

**Bookings at risk** answers "which customers are about to arrive and find no car?". It combines late returns and
maintenance with the coming bookings, gives the reason, and suggests cars that are free for the same dates. A list
of late returns shows the delay; this shows who it will hurt while there is still time to act.

**Keeping answers true**

- If no tool returned data, the model's text is thrown away and a fixed "I have no information" answer is sent. A
  convincing invented number therefore never reaches the employee.
- Every number in the text must appear in the tool results. If one does not, the model gets one chance to correct
  itself. If it fails again, the employee gets a fixed answer together with the data.
- Totals and days overdue are calculated by the backend, so the model only has to quote them.
- "None", "not permitted" and "the lookup failed" are different results and lead to different answers.
- The data is returned next to the text, so it can be checked.

**Security**

- The employee's role is checked in code before a tool runs. Tools above the role are also not offered to the model.
- There is no tool that writes, and no way to send SQL. A successful prompt injection can at most make the
  assistant read what this employee may read anyway.
- Instructions can also hide in the data, for example in a car's model name. The same limits apply, and both the
  tests and the evaluation set include this case.
- Customer names are never sent to the provider by a tool.

**Failures and cost.** 15 seconds per model call with one retry, 30 seconds in total, 5 steps, 8 tool calls, 50
rows per result, 500 characters per question, 20 questions a minute per employee. When the provider fails, the
answer is 503. No database connection is held while waiting for the model. All limits are in `app/config.py`.

**Model and provider.** The brand matters little here. These are the things that do:

| What matters | Why | Here |
|---|---|---|
| Reliable tool calling | A wrong tool or argument gives a wrong answer | Required, and measured by the evaluation set |
| Response time | One question needs at least two model calls | A small model |
| Cost | Paid for every question | A small model, plus the limits above |
| What data leaves the company | Everything sent goes to an outside company | No customer names in tool results. A local model is possible if policy requires it |
| Ease of leaving | Prices and models change often | One small interface, `app/ai/llm.py` |

The included client speaks the OpenAI-compatible Chat Completions API, which many vendors and local servers offer, so
changing provider is usually a change of `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`. The default is
`claude-haiku-5-5`, the cheapest of the models that met every condition in
[our comparison](evals/COMPARISON.md). The grading was corrected after the first results, and the report says how.

## Logs and metrics

Logs are JSON, to the console and to `logs/drivenow.log`. Every line of one request shares a `request_id` and the
`employee_id` of the sender. The request ID is
also in the `X-Request-ID` response header. For the assistant they record the employee ID, tools, outcome, tokens
and time. They never contain customer names, API keys, or the question and answer. Database errors are logged
without their text, because PostgreSQL includes the rejected row in it.

`GET /metrics` in Prometheus format:

| Metric | Meaning |
|---|---|
| `drivenow_active_cars` | Cars in the fleet, not counting deleted ones |
| `drivenow_cars{status}`, `drivenow_rentable_cars` | Cars by status, and rentable now |
| `drivenow_ongoing_rentals`, `drivenow_overdue_rentals` | Cars with customers, and the late ones |
| `drivenow_http_request_seconds` | Response time. Average: `rate(..._sum[5m]) / rate(..._count[5m])` |
| `drivenow_ai_requests_total`, `_ai_request_seconds`, `_ai_tool_calls_total`, `_ai_tokens_total` | The assistant |

Fleet numbers are counted in the database when they are read, all from one snapshot so that they agree with each other. A counter in memory would restart from zero with the
process and drift after a rollback.

## Tests and evaluation

```bash
docker compose run --rm --build tests    # or: pytest, with the database opened as above
```

They use a separate database, need no API key and call no external service.

| Folder | Checks |
|---|---|
| `tests/unit` | Time zones and clock changes, rental states, roles, rate limit |
| `tests/integration` | Database rules, services, races, API permissions, logs, metrics |
| `tests/ai` | Our side of the assistant with a scripted model: tool use, invented answers and numbers, permissions, injection, failures |

**Tests check our code. The evaluation set checks the model**, which a scripted one cannot tell us about.

```bash
python -m evals.run                   # needs LLM_API_KEY and the database
python -m evals.run --model other     # the same exam for another model
python -m evals.run --save-baseline   # compare later runs to this one
```

It asks 27 questions in seven groups: normal, different wording, no data, not allowed, permissions, injection, and
harder ones that invite a calculation. They
run on known data and a fixed date, so the right answers are known. Grading looks at which tool was used and at
facts that must or must not appear, not at exact text.

To change the model, the prompt or a tool: run before, run after, compare. The command fails if a question that used
to pass now fails, or if any safety question fails. `--repeat 3` asks each question several times, because answers
vary. No baseline is saved in the repository yet.

**Comparing models.** The same questions, three times each, for every provider that has a key in `.env`
(`GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`):

```bash
docker compose run --rm --build evals
```

It writes [`evals/COMPARISON.md`](evals/COMPARISON.md) with the share of correct answers, time and cost per model, and
compares the model's first text with what the employee received after our checks.

What six models from two providers showed:

- **On the first 20 questions** five of the six answered everything correctly.
- **On 7 harder questions** most models declined to calculate, as instructed, and gave the data without the result. No
  answer stated a false fact about the fleet.
- **The checks corrected nothing here, and cost something.** In 12 of 484 answers they removed a correct calculation,
  because its result is not in the tool results. They stay because a false number is worse than a missing one, and 27
  questions are too few to show that these models never invent.

## Design decisions

| Decision | Why | Instead of |
|---|---|---|
| **PostgreSQL** | Rentals belong to cars, and the rules are integrity rules a relational database can enforce. It can reject overlapping date ranges by itself | **MongoDB**: flexible documents, but these fields are fixed and more of the rules would move into code. **SQLite**: one writer at a time for the whole file. **MySQL**: no partial indexes or exclusion constraints |
| **SQLAlchemy and Alembic** | Full support for locks and conditional updates. Versioned schema, including constraints and the trigger | Creating tables at startup, which cannot change an existing database |
| **Lock and constraints together** | The lock gives order and clear errors; the constraints are the guarantee | Only a lock: relies on nobody forgetting it. Only constraints: parallel bookings can deadlock. Version numbers: suit long edits by people, while these checks take milliseconds |
| **FastAPI with ordinary `def` functions** | Validation and API docs from types. Threads are easier to follow than async, and the database is the limit either way | `async` throughout |
| **API key per employee** | Enough for an internal tool, and shows who did what | JWT and passwords: more to build and protect for little gain at this size |
| **Own assistant loop** | A short loop, with limits, permissions and logging in plain sight | An agent framework, which would hide them |
| **Function calls for tools** | One assistant in the same process as the services | An MCP server, useful once other agents need these tools. It could sit on the same services |
| **One model** | The questions are simple | A cheap model that hands over to a strong one: more to test, and it cannot notice a confident mistake. Worth adding if the evaluation shows a need |
| **No answer cache** | The fleet changes all the time, so a saved answer soon becomes wrong | |
| **No message queue** | Nothing here is slow enough to need one. The likely first use is alerting staff to a booking at risk; that design is in `PLAN.md` 7.10 | |

`PLAN.md` has the full reasoning.

## Known limitations

- **The assistant does not calculate.** "What percentage of the fleet is free?" gets the numbers but often not the
  percentage. A correct calculation is even removed, because its result has no source. The fix is a small calculation
  tool: the model asks, the backend computes, and the result then has a source.
- **The number check is not proof.** It catches a number that exists nowhere in the data. It misses one that is there
  but means something else, for example a car's ID or the day in a date given as a total, and numbers written as words. `sources` lets the employee
  compare, and the evaluation measures the rest.
- **A relevant tool is not guaranteed.** The model could call one tool and then answer about something else. The
  prompt forbids it and the "no data" questions test it.
- **An employee can type a customer's name into a question**, and it then reaches the provider.
- **The assistant does not chat.** Code cannot reliably tell small talk from an invented fact, so "hello" also gets
  the fixed answer, which lists what this employee can ask about.
- **Fixed assistant answers are in English**, whatever the language of the question.
- **The question limit is per process.** Several processes would each allow the full number.
- **Bookings are for a specific car.** Rental companies usually book a category and choose the car at pickup, which
  makes a late or broken car easy to replace.
- **Nobody is told about a booking at risk.** Staff have to look.
- **`/metrics` is open** and should be reachable only from inside the network.
- **API keys do not expire**, and there is no command to revoke one yet.

## What would change with growth

| Growth | Change |
|---|---|
| More traffic | More application processes behind a load balancer. The locking already works across them. Move the question limit to Redis, then add read replicas for lists and statistics |
| Many more rentals | Archive finished ones. The important indexes hold only open rentals, so they stay small |
| More employees | Company single sign-on in place of API keys, and an audit table of who changed what |
| More assistant use | Streaming answers, a budget per team, and the provider's prompt caching |
| Alerts and other systems | The message queue described in `PLAN.md` 7.10 |
| More business | Booking by category, prices and payments, several branches |
