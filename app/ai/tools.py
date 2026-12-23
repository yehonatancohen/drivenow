"""The complete list of things the model can ask for. All of them only read.

Tools call services, never the database. No result contains a customer name: names are personal
data, and free text that could carry instructions to the model.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.ai.llm import ToolCall, ToolDefinition
from app.errors import InvalidInputError
from app.models import CarStatus, Role
from app.repositories.rentals import RentalState
from app.services.cars import CarService
from app.services.fleet import FleetService
from app.services.rentals import RentalService
from app.services.views import CarView

logger = logging.getLogger(__name__)


class ToolStatus(StrEnum):
    """An empty result is OK: knowing that there are none is an answer."""

    OK = "ok"
    UNKNOWN_TOOL = "unknown_tool"
    NOT_PERMITTED = "not_permitted"
    INVALID_ARGUMENTS = "invalid_arguments"
    LOOKUP_FAILED = "lookup_failed"
    TOO_MANY_CALLS = "too_many_calls"


@dataclass(frozen=True)
class ToolResult:
    tool: str
    status: ToolStatus
    data: dict[str, Any]
    # Only when the tool ran, so they passed the check.
    arguments: dict[str, Any] = field(default_factory=dict)


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArguments(Arguments):
    pass


class AvailableCarsArguments(Arguments):
    start_date: date | None = Field(None, description="First day, YYYY-MM-DD. Omit for now.")
    end_date: date | None = Field(None, description="Return day, YYYY-MM-DD. Omit for now.")


class BookingsAtRiskArguments(Arguments):
    days_ahead: int = Field(7, ge=0, le=90, description="How many days ahead to look.")


@dataclass(frozen=True)
class Tool:
    name: str
    # Shown to the employee when a question cannot be answered.
    topic: str
    description: str
    required_role: Role
    arguments: type[Arguments]
    run: Callable[[Any], dict[str, Any]]


class ToolBox:
    def __init__(
        self, cars: CarService, rentals: RentalService, fleet: FleetService, max_rows: int
    ) -> None:
        self._cars = cars
        self._rentals = rentals
        self._fleet = fleet
        self._max_rows = max_rows
        tools = [
            Tool(
                "get_available_cars",
                "available cars",
                "Cars that can be rented. Without dates: cars that can be handed over right now, "
                "not counting cars reserved for today. With both dates: cars free for all of them.",
                Role.VIEWER,
                AvailableCarsArguments,
                self._available_cars,
            ),
            Tool(
                "get_vehicles_under_maintenance",
                "cars in maintenance",
                "Cars in maintenance now, with the estimated end date if known.",
                Role.VIEWER,
                NoArguments,
                self._under_maintenance,
            ),
            Tool(
                "get_vehicle_statistics",
                "fleet totals",
                "Totals for the whole fleet: cars, cars by status, cars rentable now, ongoing and "
                "overdue rentals, upcoming bookings. Best for counts and summaries.",
                Role.VIEWER,
                NoArguments,
                self._statistics,
            ),
            Tool(
                "get_ongoing_rentals",
                "ongoing rentals",
                "Rentals where the customer has the car now. Marks the overdue ones.",
                Role.OPERATOR,
                NoArguments,
                self._ongoing_rentals,
            ),
            Tool(
                "get_bookings_at_risk",
                "bookings at risk",
                "Bookings starting soon whose car is late or in maintenance, with the reason and "
                "cars that could replace it.",
                Role.OPERATOR,
                BookingsAtRiskArguments,
                self._bookings_at_risk,
            ),
        ]
        self._tools = {tool.name: tool for tool in tools}

    def definitions_for(self, role: Role) -> list[ToolDefinition]:
        """Only the tools this role may use. The model does not learn that others exist."""
        return [
            ToolDefinition(tool.name, tool.description, tool.arguments.model_json_schema())
            for tool in self._tools.values()
            if role.includes(tool.required_role)
        ]

    def topics_for(self, role: Role) -> list[str]:
        return [tool.topic for tool in self._tools.values() if role.includes(tool.required_role)]

    def run(self, call: ToolCall, role: Role) -> ToolResult:
        """Check a call and run it. The model's request is never trusted.

        The role is checked again here, because hiding a tool from the model does not stop it from
        asking for one.
        """
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult("unknown", ToolStatus.UNKNOWN_TOOL, {})
        if not role.includes(tool.required_role):
            return ToolResult(tool.name, ToolStatus.NOT_PERMITTED, {})
        try:
            arguments = tool.arguments.model_validate_json(call.arguments or "{}")
            return ToolResult(
                tool.name,
                ToolStatus.OK,
                tool.run(arguments),
                arguments.model_dump(exclude_none=True),
            )
        except ValidationError as error:
            problems = [f"{item['loc']}: {item['msg']}" for item in error.errors()]
            return ToolResult(tool.name, ToolStatus.INVALID_ARGUMENTS, {"problems": problems})
        except InvalidInputError as error:
            return ToolResult(tool.name, ToolStatus.INVALID_ARGUMENTS, {"problems": [str(error)]})
        except SQLAlchemyError as error:
            logger.error("ai.tool_failed", extra={"tool": tool.name, "error": type(error).__name__})
            return ToolResult(tool.name, ToolStatus.LOOKUP_FAILED, {})

    def _available_cars(self, arguments: AvailableCarsArguments) -> dict[str, Any]:
        start, end = arguments.start_date, arguments.end_date
        if start is None and end is None:
            return self._rows([_car(car) for car in self._fleet.rentable_now(limit=None)])
        if start is None or end is None:
            raise InvalidInputError("Send both start_date and end_date, or neither.")
        return self._rows([_car(car) for car in self._fleet.free_for(start, end, limit=None)])

    def _under_maintenance(self, arguments: NoArguments) -> dict[str, Any]:
        cars = self._cars.list_cars(CarStatus.MAINTENANCE, limit=None)
        return self._rows(
            [{**_car(car), "maintenance_until": car.maintenance_until} for car in cars]
        )

    def _statistics(self, arguments: NoArguments) -> dict[str, Any]:
        stats = self._fleet.statistics()
        return {
            "total_cars": stats.total_cars,
            "cars_by_status": {str(status): n for status, n in stats.cars_by_status.items()},
            "rentable_now": stats.rentable_now,
            "ongoing_rentals": stats.ongoing_rentals,
            "overdue_rentals": stats.overdue_rentals,
            "upcoming_bookings": stats.upcoming_bookings,
        }

    def _ongoing_rentals(self, arguments: NoArguments) -> dict[str, Any]:
        rentals = self._rentals.list_rentals(RentalState.ACTIVE, limit=None)
        rows = [
            {
                "rental_id": rental.id,
                "car_id": rental.car_id,
                "car_model": rental.car_model,
                "start_date": rental.start_date,
                "end_date": rental.end_date,
                "is_overdue": rental.is_overdue,
                "days_overdue": rental.days_overdue,
            }
            for rental in rentals
        ]
        return {"overdue": sum(rental.is_overdue for rental in rentals), **self._rows(rows)}

    def _bookings_at_risk(self, arguments: BookingsAtRiskArguments) -> dict[str, Any]:
        bookings = self._fleet.bookings_at_risk(arguments.days_ahead, limit=None)
        return self._rows(
            [
                {
                    "rental_id": booking.rental_id,
                    "car_id": booking.car_id,
                    "car_model": booking.car_model,
                    "start_date": booking.start_date,
                    "end_date": booking.end_date,
                    "reason": str(booking.reason),
                    "replacement_cars": [_car(car) for car in booking.replacement_cars],
                }
                for booking in bookings
            ]
        )

    def _rows(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """The total is counted here, so it is right even when not all rows are sent."""
        return {
            "total": len(rows),
            "all_rows_included": len(rows) <= self._max_rows,
            "rows": rows[: self._max_rows],
        }


def _car(car: CarView) -> dict[str, Any]:
    return {"car_id": car.id, "model": car.model, "year": car.year}
