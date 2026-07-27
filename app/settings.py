from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str = "postgresql+asyncpg://devmem:devmem@localhost:5432/devmem"
    qdrant_url: str = "http://localhost:6333"
    sentry_dsn: str = ""  # empty = Sentry disabled (e.g. local dev without .env)
    rrf_k: int = 60  # RRF constant; tune on golden set later (some benchmarks favor ~30)

    # OpenAI-compatible gateway for generation (happyapi.org); empty key = /query disabled
    llm_base_url: str = "https://happyapi.org/v1"
    llm_api_key: str = ""
    llm_model: str = "claude-haiku-4-5-20251001"
    llm_price_in: float = 1.0  # USD per 1M tokens, for cost estimates in query_logs
    llm_price_out: float = 5.0


settings = Settings()
