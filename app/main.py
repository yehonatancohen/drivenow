"""Builds the application and connects its parts."""

from fastapi import FastAPI

from app.ai.factory import make_assistant, make_llm_client
from app.ai.llm import LLMClient
from app.api import assistant, cars, rentals, system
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


def create_app(
    settings: Settings | None = None, clock: Clock | None = None, llm: LLMClient | None = None
) -> FastAPI:
    """Tests pass their own settings, a fixed clock and a scripted model."""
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
    services = Services(
        cars=CarService(sessions, clock),
        rentals=RentalService(sessions, clock),
        fleet=fleet,
        employees=EmployeeService(sessions),
    )
    app.state.services = services
    llm = llm or make_llm_client(settings)
    app.state.assistant = llm and make_assistant(
        llm, settings, clock, metrics, services.cars, services.rentals, fleet
    )
    register_request_middleware(app, metrics)
    register_error_handlers(app)
    for router in (cars.router, rentals.router, assistant.router, system.router):
        app.include_router(router)
    return app
