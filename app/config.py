"""Application settings, read from environment variables or a local .env file."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    database_url: str = "postgresql+psycopg://drivenow:drivenow@localhost:5432/drivenow"
    business_timezone: str = "Asia/Jerusalem"

    log_level: str = "INFO"
    log_file: str = "logs/drivenow.log"

    seed_demo_data: bool = False

    llm_api_key: SecretStr | None = None
    llm_base_url: str = "https://api.anthropic.com/v1/"
    llm_model: str = "claude-haiku-5-5"
    llm_reasoning_effort: str | None = None
    llm_timeout_seconds: float = 15
    llm_max_retries: int = 1
    # Includes the thinking of models that think before answering.
    llm_max_output_tokens: int = 2000

    ai_max_steps: int = 5
    ai_max_tool_calls: int = 8
    ai_total_timeout_seconds: float = 30
    ai_max_rows: int = 50
    ai_requests_per_minute: int = 20
