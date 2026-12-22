import hashlib
import logging
import secrets

from app.db import SessionFactory, transaction
from app.errors import AuthenticationError
from app.models import Employee, Role
from app.repositories.employees import EmployeeRepository
from app.services.views import EmployeeView

logger = logging.getLogger(__name__)


def hash_api_key(api_key: str) -> str:
    """Plain SHA-256 is enough because keys are long and random, unlike passwords."""
    return hashlib.sha256(api_key.encode()).hexdigest()


class EmployeeService:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def create(self, name: str, role: Role) -> str:
        """Add an employee and return the API key. This is the only time the key is visible."""
        api_key = secrets.token_urlsafe(32)
        with transaction(self._sessions) as session:
            employee = Employee(name=name, role=role, api_key_hash=hash_api_key(api_key))
            EmployeeRepository(session).add(employee)
        logger.info("employee.created", extra={"employee_id": employee.id, "role": role})
        return api_key

    def authenticate(self, api_key: str | None) -> EmployeeView:
        if api_key:
            with transaction(self._sessions) as session:
                employee = EmployeeRepository(session).get_by_key_hash(hash_api_key(api_key))
                if employee is not None:
                    return EmployeeView(employee.id, employee.name, Role(employee.role))
        raise AuthenticationError("Missing or unknown API key.")
