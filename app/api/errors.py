"""Turns errors into HTTP responses. The only place that maps business errors to status codes."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.errors import (
    AssistantUnavailableError,
    AuthenticationError,
    ConflictError,
    DriveNowError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitedError,
)

logger = logging.getLogger(__name__)

STATUS_CODES: dict[type[DriveNowError], int] = {
    AuthenticationError: 401,
    PermissionDeniedError: 403,
    NotFoundError: 404,
    ConflictError: 409,
    InvalidInputError: 422,
    RateLimitedError: 429,
    AssistantUnavailableError: 503,
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DriveNowError)
    def business_error(request: Request, error: DriveNowError) -> JSONResponse:
        status_code = STATUS_CODES[type(error)]
        logger.warning(
            "request.rejected", extra={"error": type(error).__name__, "status": status_code}
        )
        return JSONResponse({"detail": str(error)}, status_code)

    @app.exception_handler(SQLAlchemyError)
    def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
        # The error text can contain a rejected row with a customer name, so only its type and
        # PostgreSQL code are logged.
        original = getattr(error, "orig", None)
        logger.error(
            "database.error",
            extra={
                "error": type(error).__name__,
                "sqlstate": getattr(original, "sqlstate", None),
            },
        )
        if isinstance(error, OperationalError):
            return JSONResponse({"detail": "The database is not available right now."}, 503)
        return JSONResponse({"detail": "Internal error."}, 500)
