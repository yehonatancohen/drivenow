"""Command-line tasks: `python -m app.cli seed` and `python -m app.cli create-employee`."""

import argparse

from app.clock import Clock
from app.config import Settings
from app.db import make_engine, make_session_factory
from app.models import Role
from app.seed import seed_demo_data
from app.services.employees import EmployeeService


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "seed", help="add demo data if SEED_DEMO_DATA is on and the database is empty"
    )
    create = commands.add_parser(
        "create-employee", help="add an employee and print the API key once"
    )
    create.add_argument("--name", required=True)
    create.add_argument("--role", required=True, choices=[role.value for role in Role])
    arguments = parser.parse_args()

    settings = Settings()
    sessions = make_session_factory(make_engine(settings.database_url))
    if arguments.command == "create-employee":
        key = EmployeeService(sessions).create(arguments.name, Role(arguments.role))
        print(f"API key (shown only now): {key}")
    elif not settings.seed_demo_data:
        print("Demo data is off.")
    elif seed_demo_data(sessions, Clock(settings.business_timezone)):
        print("Demo data added.")
    else:
        print("The database already has data.")


if __name__ == "__main__":
    main()
