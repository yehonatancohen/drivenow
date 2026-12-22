"""Errors the business layer can raise. The API layer decides how each one looks over HTTP."""


class DriveNowError(Exception):
    """Base class. The message is safe to show to an employee."""


class InvalidInputError(DriveNowError):
    """The request can never succeed as sent, for example an end date before the start date."""


class NotFoundError(DriveNowError):
    """The car, rental or employee does not exist."""


class ConflictError(DriveNowError):
    """The request is valid but the current state does not allow it."""


class AuthenticationError(DriveNowError):
    """The API key is missing or unknown."""


class PermissionDeniedError(DriveNowError):
    """The employee's role does not allow this action."""


class RateLimitedError(DriveNowError):
    """The employee asked too many questions in a short time."""


class AssistantUnavailableError(DriveNowError):
    """The assistant is not configured, or its provider failed."""
