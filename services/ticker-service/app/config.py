from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TickerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    redis_url: str = Field(default="redis://redis:6379/0", min_length=1)
    allowed_origins: str = Field(default="http://localhost:3000", min_length=1)
    max_subscribed_instruments: int = Field(default=20, ge=1, le=50)
    redis_block_ms: int = Field(default=1000, ge=100, le=5000)
    # A subscribed stream may be legitimately quiet; the heartbeat proves the socket is
    # alive so a browser does not tear down a healthy connection as stale.
    heartbeat_interval_ms: int = Field(default=15000, ge=100, le=60000)
    # Market service gRPC for real order book
    market_grpc_url: str = Field(default="market-service:50051", min_length=1)
    # How often to poll the market service for order book updates (ms)
    order_book_poll_ms: int = Field(default=200, ge=50, le=2000)

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must use Redis protocol")
        return value

    @property
    def origin_set(self) -> set[str]:
        return {origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()}