from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Employee


class EmployeeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, employee: Employee) -> None:
        self._session.add(employee)
        self._session.flush()

    def get_by_key_hash(self, api_key_hash: str) -> Employee | None:
        return self._session.scalar(select(Employee).where(Employee.api_key_hash == api_key_hash))

    def count(self) -> int:
        return self._session.scalar(select(func.count()).select_from(Employee)) or 0
