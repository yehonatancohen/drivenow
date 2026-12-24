import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint

from app.logging_setup import RequestContext, request_context
from app.metrics import Metrics

logger = logging.getLogger(__name__)


def register_request_middleware(app: FastAPI, metrics: Metrics) -> None:
    @app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Give the request an ID, measure it, and log its outcome."""
        current_id = uuid.uuid4().hex
        token = request_context.set(RequestContext(request_id=current_id))
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = current_id
            return response
        finally:
            seconds = time.perf_counter() - started
            # The route pattern, not the real path, so that each car does not become its own metric.
            route = getattr(request.scope.get("route"), "path", "unknown")
            metrics.request_seconds.labels(request.method, route, str(status)).observe(seconds)
            logger.info(
                "http.request",
                extra={
                    "method": request.method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(seconds * 1000, 1),
                },
            )
            request_context.reset(token)
