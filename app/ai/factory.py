from app.ai.assistant import Assistant, AssistantLimits
from app.ai.llm import LLMClient
from app.ai.openai_client import OpenAICompatibleClient
from app.ai.rate_limit import RateLimiter
from app.ai.tools import ToolBox
from app.clock import Clock
from app.config import Settings
from app.metrics import Metrics
from app.services.cars import CarService
from app.services.fleet import FleetService
from app.services.rentals import RentalService


def make_llm_client(settings: Settings) -> LLMClient | None:
    """None when no key is set. The rest of the application works without an assistant."""
    if settings.llm_api_key is None:
        return None
    return OpenAICompatibleClient(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        max_output_tokens=settings.llm_max_output_tokens,
        reasoning_effort=settings.llm_reasoning_effort,
    )


def make_assistant(
    llm: LLMClient,
    settings: Settings,
    clock: Clock,
    metrics: Metrics,
    cars: CarService,
    rentals: RentalService,
    fleet: FleetService,
) -> Assistant:
    return Assistant(
        llm=llm,
        tools=ToolBox(cars, rentals, fleet, settings.ai_max_rows),
        clock=clock,
        metrics=metrics,
        rate_limiter=RateLimiter(settings.ai_requests_per_minute),
        limits=AssistantLimits(
            max_steps=settings.ai_max_steps,
            max_tool_calls=settings.ai_max_tool_calls,
            total_seconds=settings.ai_total_timeout_seconds,
        ),
    )
