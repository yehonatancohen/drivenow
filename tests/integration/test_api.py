"""The HTTP layer: permissions, status codes and responses. Rules are tested with the services."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import SessionFactory
from tests.factories import add_car


def test_requests_without_a_valid_key_are_refused(client: TestClient) -> None:
    assert client.get("/cars").status_code == 401
    assert client.get("/cars", headers={"X-API-Key": "wrong"}).status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "body", "lowest_role"),
    [
        ("GET", "/cars", None, "viewer"),
        ("GET", "/cars/available", None, "viewer"),
        ("GET", "/fleet/statistics", None, "viewer"),
        ("POST", "/cars", {"model": "Mazda 3", "year": 2022}, "operator"),
        ("PATCH", "/cars/1", {"year": 2021}, "operator"),
        ("GET", "/rentals", None, "operator"),
        ("GET", "/bookings/at-risk", None, "operator"),
        (
            "POST",
            "/rentals",
            {"car_id": 1, "customer_name": "D", "end_date": "2027-01-18"},
            "operator",
        ),
        ("DELETE", "/cars/1", None, "admin"),
    ],
)
def test_each_route_needs_its_role(
    client: TestClient,
    sessions: SessionFactory,
    keys: dict[str, dict[str, str]],
    method: str,
    path: str,
    body: dict[str, object] | None,
    lowest_role: str,
) -> None:
    add_car(sessions)
    roles = ["viewer", "operator", "admin"]
    allowed_from = roles.index(lowest_role)
    for role in roles[:allowed_from]:
        assert client.request(method, path, json=body, headers=keys[role]).status_code == 403
    assert client.request(method, path, json=body, headers=keys[lowest_role]).status_code < 300


def test_permission_is_checked_before_the_request_body(
    client: TestClient, keys: dict[str, dict[str, str]]
) -> None:
    """Someone without permission learns nothing about what the request should look like."""
    incomplete = {"car_id": 1}
    assert client.post("/rentals", json=incomplete, headers=keys["viewer"]).status_code == 403
    assert client.post("/rentals", json=incomplete, headers=keys["operator"]).status_code == 422


def test_rental_flow(client: TestClient, keys: dict[str, dict[str, str]]) -> None:
    client.headers.update(keys["admin"])
    car = client.post("/cars", json={"model": " Kia Niro ", "year": 2024})
    assert (car.status_code, car.json()["model"]) == (201, "Kia Niro")
    car_id = car.json()["id"]

    dates = {"start_date": "2027-01-15", "end_date": "2027-01-18"}
    booking = client.post("/bookings", json={"car_id": car_id, "customer_name": "Dana", **dates})
    assert booking.json()["state"] == "booked"
    assert client.get("/cars/available").json() == []

    path = f"/rentals/{booking.json()['id']}"
    assert client.post(f"{path}/pickup").json()["state"] == "active"
    assert client.get("/cars", params={"status": "in_use"}).json()[0]["id"] == car_id
    assert client.post(f"{path}/extend", json={"end_date": "2027-01-20"}).status_code == 200
    assert client.post(f"{path}/cancel").status_code == 409
    assert client.post(f"{path}/return").json()["state"] == "returned"
    assert client.post(f"{path}/return").status_code == 409
    assert client.get("/rentals", params={"state": "returned"}).json()[0]["customer_name"] == "Dana"
    assert client.delete(f"/cars/{car_id}").status_code == 204
    assert client.get(f"/cars/{car_id}").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"car_id": 1, "customer_name": " ", "end_date": "2027-01-18"},
        {"car_id": 1, "customer_name": "Dana", "end_date": "2027-01-15"},
        {
            "car_id": 1,
            "customer_name": "Dana",
            "end_date": "2027-01-18",
            "start_date": "2027-01-20",
        },
    ],
    ids=["blank name", "ends today", "unexpected field"],
)
def test_invalid_input(
    client: TestClient,
    sessions: SessionFactory,
    keys: dict[str, dict[str, str]],
    body: dict[str, object],
) -> None:
    add_car(sessions)
    assert client.post("/rentals", json=body, headers=keys["operator"]).status_code == 422


def test_one_date_is_not_enough(client: TestClient, keys: dict[str, dict[str, str]]) -> None:
    response = client.get(
        "/cars/available", params={"start_date": "2027-01-20"}, headers=keys["viewer"]
    )
    assert response.status_code == 422


def test_maintenance_response_lists_affected_bookings(
    client: TestClient, sessions: SessionFactory, keys: dict[str, dict[str, str]]
) -> None:
    client.headers.update(keys["operator"])
    booking = {"car_id": add_car(sessions), "customer_name": "Dana"}
    client.post("/bookings", json={**booking, "start_date": "2027-01-18", "end_date": "2027-01-20"})
    response = client.patch("/cars/1", json={"status": "maintenance"})
    assert response.json()["car"]["status"] == "maintenance"
    assert len(response.json()["bookings_at_risk"]) == 1


def test_null_removes_the_maintenance_estimate(
    client: TestClient, sessions: SessionFactory, keys: dict[str, dict[str, str]]
) -> None:
    client.headers.update(keys["operator"])
    add_car(sessions)
    until = {"status": "maintenance", "maintenance_until": "2027-01-20"}
    client.patch("/cars/1", json=until)
    renamed = client.patch("/cars/1", json={"model": "Mazda 6"}).json()["car"]
    assert renamed["maintenance_until"] == "2027-01-20"
    cleared = client.patch("/cars/1", json={"maintenance_until": None}).json()["car"]
    assert cleared["maintenance_until"] is None


def test_health_and_metrics(
    client: TestClient, sessions: SessionFactory, keys: dict[str, dict[str, str]]
) -> None:
    add_car(sessions)
    assert client.get("/health").json() == {"status": "ok"}
    client.get("/cars/1", headers=keys["viewer"])
    metrics = client.get("/metrics").text
    assert "drivenow_active_cars 1.0" in metrics
    assert "drivenow_ongoing_rentals 0.0" in metrics
    assert 'drivenow_http_request_seconds_count{method="GET",route="/cars/{car_id}"' in metrics


def test_logs_have_a_request_id_and_no_customer_name(
    client: TestClient,
    sessions: SessionFactory,
    keys: dict[str, dict[str, str]],
    log_file: Path,
) -> None:
    body = {"car_id": add_car(sessions), "customer_name": "Secret Person", "end_date": "2027-01-18"}
    started = client.post("/rentals", json=body, headers=keys["operator"])
    client.post("/rentals", json=body, headers=keys["operator"])
    lines = [json.loads(line) for line in log_file.read_text().splitlines()]
    events = {
        line["event"] for line in lines if line["request_id"] == started.headers["X-Request-ID"]
    }
    assert events == {"rental.started", "http.request"}
    senders = {line["employee_id"] for line in lines if line["event"].startswith("rental.")}
    assert len(senders) == 1 and None not in senders
    assert "Secret Person" not in log_file.read_text()
    assert keys["operator"]["X-API-Key"] not in log_file.read_text()


def test_unexpected_database_errors_do_not_leak_the_row(
    client: TestClient,
    sessions: SessionFactory,
    keys: dict[str, dict[str, str]],
    log_file: Path,
) -> None:
    """PostgreSQL puts the whole rejected row in its error text."""
    add_car(sessions)
    with sessions.begin() as session:
        session.execute(text("ALTER TABLE rentals ADD CONSTRAINT nobody CHECK (false) NOT VALID"))
    try:
        body = {"car_id": 1, "customer_name": "Secret Person", "end_date": "2027-01-18"}
        response = client.post("/rentals", json=body, headers=keys["operator"])
    finally:
        with sessions.begin() as session:
            session.execute(text("ALTER TABLE rentals DROP CONSTRAINT nobody"))
    assert response.status_code == 409
    assert "Secret Person" not in response.text + log_file.read_text()
