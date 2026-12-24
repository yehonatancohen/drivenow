"""Structured logs, one JSON object per line, to the console and to a file."""

import json
import logging
import sys
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path


@dataclass
class RequestContext:
    """Added to every log line of a request: which request it is, and who sent it."""

    request_id: str | None = None
    employee_id: int | None = None


# One object per request, filled in by the middleware and then by authentication. It is changed in
# place, because a new value set in one thread would not be seen by the next.
request_context: ContextVar[RequestContext] = ContextVar("request_context")


def current_request() -> RequestContext:
    return request_context.get(RequestContext())


_STANDARD_FIELDS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        request = current_request()
        line = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.getMessage(),
            "logger": record.name,
            "request_id": request.request_id,
            "employee_id": request.employee_id,
            **{key: val for key, val in record.__dict__.items() if key not in _STANDARD_FIELDS},
        }
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str, ensure_ascii=False)


def configure_logging(level: str, log_file: str) -> None:
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        RotatingFileHandler(log_file, maxBytes=10_000_000, backupCount=5, encoding="utf-8"),
    ]
    for handler in handlers:
        handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=handlers, force=True)
    # Provider libraries log request details at INFO, which we do not want in our files.
    for noisy in ("httpx", "httpx2", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
