from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEVELOPMENT_ORDER_SERVICE_TOKEN = "local_dev_order_wallet_token_change_me"


class MatchingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(min_length=1)
    grpc_port: int = Field(default=50053, ge=1024, le=65535)
    grpc_workers: int = Field(default=16, ge=1, le=128)
    environment: str = Field(default="development", min_length=1)
    order_service_token: SecretStr = SecretStr(DEVELOPMENT_ORDER_SERVICE_TOKEN)
    market_grpc_target: str = Field(default="market-service:50052", min_length=1)
    market_connect_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    day_expiry_poll_seconds: float = Field(default=1.0, gt=0.1, le=30)

    @model_validator(mode="after")
    def require_configured_internal_token(self):
        if self.environment != "development" and self.order_service_token.get_secret_value() == DEVELOPMENT_ORDER_SERVICE_TOKEN:
            raise ValueError("ORDER_SERVICE_TOKEN must be configured outside development")
        return self