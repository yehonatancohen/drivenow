"""What endpoints receive: the services, and the employee who sent the request."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request, Security
from fastapi.security import APIKeyHeader

from app.errors import PermissionDeniedError
from app.logging_setup import current_request
from app.models import Role
from app.services.cars import CarService
from app.services.employees import EmployeeService
from app.services.fleet import FleetService
from app.services.rentals import RentalService
from app.services.views import EmployeeView


@dataclass(frozen=True)
class Services:
    """Built once when the application starts."""

    cars: CarService
    rentals: RentalService
    fleet: FleetService
    employees: EmployeeService


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def current_employee(
    services: ServicesDep, api_key: Annotated[str | None, Security(_api_key_header)]
) -> EmployeeView:
    employee = services.employees.authenticate(api_key)
    current_request().employee_id = employee.id
    return employee


EmployeeDep = Annotated[EmployeeView, Depends(current_employee)]


def require(role: Role) -> Callable[[EmployeeView], EmployeeView]:
    """Dependency that lets in only employees with at least this role."""

    def check(employee: EmployeeDep) -> EmployeeView:
        if not employee.role.includes(role):
            raise PermissionDeniedError(f"This action requires the {role} role.")
        return employee

    return check


Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]
