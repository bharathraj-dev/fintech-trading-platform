from decimal import Decimal

from pydantic import Field, field_validator

from common.settings import ServiceSettings


class MarketSettings(ServiceSettings):
    redis_url: str = Field(default="redis://redis:6379/0", min_length=1)
    simulator_seed: str = Field(default="fintech-sim-v1", min_length=1, max_length=128)
    tick_interval_seconds: Decimal = Field(default=Decimal("1"), gt=0, le=60)
    grpc_port: int = Field(default=50052, ge=1024, le=65535)
    # Raw ticks are only read by the rolling 24h statistics, so a week is generous.
    tick_retention_days: int = Field(default=7, ge=1, le=365)
    retention_interval_seconds: int = Field(default=3600, ge=60, le=86400)

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must use Redis protocol")
        return value