"""Database connection and transaction handling."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.errors import ConflictError

logger = logging.getLogger(__name__)

SessionFactory = sessionmaker[Session]

# What to tell the employee when the database rejects a write.
_CONSTRAINT_MESSAGES = {
    "no_overlapping_rentals": "The car is already booked for some of these dates.",
    "one_active_rental": "The car is already with another customer.",
}


def make_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        pool_pre_ping=True,
        # Keeps customer names out of error messages, and so out of the logs.
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )


def make_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def transaction(sessions: SessionFactory, snapshot: bool = False) -> Iterator[Session]:
    """Run one business operation: commit at the end, or undo everything on any error.

    A write rejected by a database constraint becomes a ConflictError. The original error is dropped
    on purpose, because PostgreSQL puts the rejected row, with the customer name, in its text.

    By default each query sees the newest committed data. With snapshot, all queries see the data as
    it was at the first one. Meant for reading only.
    """
    try:
        with sessions.begin() as session:
            if snapshot:
                session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            yield session
    except IntegrityError as error:
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        logger.warning("database.constraint_rejected", extra={"constraint": constraint})
        message = _CONSTRAINT_MESSAGES.get(
            constraint or "", "The change conflicts with the current data."
        )
        raise ConflictError(message) from None
