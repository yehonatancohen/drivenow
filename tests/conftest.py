"""Shared fixtures. Tests run against a real PostgreSQL, because the rules live there."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text

from app.clock import FixedClock
from app.db import SessionFactory, make_engine, make_session_factory
from app.services.cars import CarService
from app.services.fleet import FleetService
from app.services.rentals import RentalService

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://drivenow:drivenow@localhost:5432/drivenow_test"
)


def alembic_config() -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    return config


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """An empty test database with the real migrations applied."""
    url = make_url(TEST_DATABASE_URL)
    assert url.database and url.database.endswith("_test"), "refusing to wipe a non-test database"
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    server.dispose()
    command.upgrade(alembic_config(), "head")
    engine = make_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(engine: Engine) -> SessionFactory:
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE cars, rentals, employees RESTART IDENTITY"))
    return make_session_factory(engine)


@pytest.fixture
def clock() -> FixedClock:
    """Friday, 15 January 2027, noon in Israel."""
    return FixedClock(datetime(2027, 1, 15, 10, 0, tzinfo=UTC))


@pytest.fixture
def cars(sessions: SessionFactory, clock: FixedClock) -> CarService:
    return CarService(sessions, clock)


@pytest.fixture
def rentals(sessions: SessionFactory, clock: FixedClock) -> RentalService:
    return RentalService(sessions, clock)


@pytest.fixture
def fleet(sessions: SessionFactory, clock: FixedClock) -> FleetService:
    return FleetService(sessions, clock)
