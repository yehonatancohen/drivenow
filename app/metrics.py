"""Prometheus metrics."""

import logging
from collections.abc import Iterable

from prometheus_client import CollectorRegistry, Counter, Histogram
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy.exc import SQLAlchemyError

from app.services.fleet import FleetService

logger = logging.getLogger(__name__)


class FleetCollector(Collector):
    """Counts the fleet in the database each time metrics are read.

    Counting up and down in memory would restart from zero with the process, differ between several
    processes, and drift when a transaction is undone.
    """

    def __init__(self, fleet: FleetService) -> None:
        self._fleet = fleet

    def describe(self) -> Iterable[GaugeMetricFamily]:
        # Without this, registering the collector would already query the database.
        return []

    def collect(self) -> Iterable[GaugeMetricFamily]:
        try:
            stats = self._fleet.statistics()
        except SQLAlchemyError as error:
            logger.error("metrics.fleet_unavailable", extra={"error": type(error).__name__})
            return
        by_status = GaugeMetricFamily(
            "drivenow_cars", "Cars by physical status.", labels=["status"]
        )
        for status, count in stats.cars_by_status.items():
            by_status.add_metric([status], count)
        yield by_status
        yield GaugeMetricFamily(
            "drivenow_active_cars",
            "Cars in the fleet, not counting deleted ones.",
            stats.total_cars,
        )
        yield GaugeMetricFamily(
            "drivenow_rentable_cars", "Cars that can be rented right now.", stats.rentable_now
        )
        yield GaugeMetricFamily(
            "drivenow_ongoing_rentals", "Cars with a customer.", stats.ongoing_rentals
        )
        yield GaugeMetricFamily(
            "drivenow_overdue_rentals",
            "Ongoing rentals past their end date.",
            stats.overdue_rentals,
        )


class Metrics:
    def __init__(self, fleet: FleetService) -> None:
        self.registry = CollectorRegistry()
        self.registry.register(FleetCollector(fleet))
        # Average response time = rate of _sum divided by rate of _count.
        self.request_seconds = Histogram(
            "drivenow_http_request_seconds",
            "Response time of HTTP requests.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.ai_requests = Counter(
            "drivenow_ai_requests", "Questions by outcome.", ["outcome"], registry=self.registry
        )
        self.ai_seconds = Histogram(
            "drivenow_ai_request_seconds",
            "Time to answer a question.",
            buckets=(0.5, 1, 2, 5, 10, 20, 30, 60),
            registry=self.registry,
        )
        self.ai_tool_calls = Counter(
            "drivenow_ai_tool_calls",
            "Tool calls by result.",
            ["tool", "result"],
            registry=self.registry,
        )
        self.ai_tokens = Counter(
            "drivenow_ai_tokens", "Tokens used.", ["direction"], registry=self.registry
        )
