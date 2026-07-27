from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str = "postgresql+asyncpg://devmem:devmem@localhost:5432/devmem"
    qdrant_url: str = "http://localhost:6333"
    sentry_dsn: str = ""  # empty = Sentry disabled (e.g. local dev without .env)
    rrf_k: int = 60  # RRF constant; tune on golden set later (some benchmarks favor ~30)


settings = Settings()
