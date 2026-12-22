"""Builds the application and connects its parts."""

from fastapi import FastAPI

from app.api import cars, rentals, system
from app.api.dependencies import Services
from app.api.errors import register_error_handlers
from app.api.middleware import register_request_middleware
from app.clock import Clock
from app.config import Settings
from app.db import make_engine, make_session_factory
from app.logging_setup import configure_logging
from app.metrics import Metrics
from app.services.cars import CarService
from app.services.employees import EmployeeService
from app.services.fleet import FleetService
from app.services.rentals import RentalService


def create_app(settings: Settings | None = None, clock: Clock | None = None) -> FastAPI:
    settings = settings or Settings()
    clock = clock or Clock(settings.business_timezone)
    configure_logging(settings.log_level, settings.log_file)

    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    fleet = FleetService(sessions, clock)
    metrics = Metrics(fleet)

    app = FastAPI(
        title="DriveNow",
        description="Fleet and rental management. Press Authorize and enter your API key.",
    )
    app.state.engine = engine
    app.state.metrics = metrics
    app.state.services = Services(
        cars=CarService(sessions, clock),
        rentals=RentalService(sessions, clock),
        fleet=fleet,
        employees=EmployeeService(sessions),
    )
    register_request_middleware(app, metrics)
    register_error_handlers(app)
    for router in (cars.router, rentals.router, system.router):
        app.include_router(router)
    return app
