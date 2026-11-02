from pydantic import Field, SecretStr, field_validator, model_validator

from common.settings import ServiceSettings


class RiskServiceSettings(ServiceSettings):
    grpc_port: int = Field(default=50051, ge=1024, le=65535)
    grpc_workers: int = Field(default=16, ge=1, le=128)
    wallet_service_url: str = Field(default="http://wallet-service:8000", min_length=1)
    market_service_url: str = Field(default="http://market-service:8000", min_length=1)
    portfolio_grpc_target: str = Field(default="portfolio-service:50054", min_length=1)
    market_grpc_target: str = Field(default="market-service:50052", min_length=1)
    # This service always configures the token, so narrowing the Optional base field is intended.
    order_service_token: SecretStr = SecretStr("local_dev_order_wallet_token_change_me")  # pyright: ignore[reportIncompatibleVariableOverride]
    market_data_max_age_seconds: int = Field(default=5, ge=1, le=300)

    @field_validator("wallet_service_url")
    @classmethod
    def validate_wallet_service_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("WALLET_SERVICE_URL must use HTTP or HTTPS")
        return value.rstrip("/")

    @field_validator("market_service_url")
    @classmethod
    def validate_market_service_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("MARKET_SERVICE_URL must use HTTP or HTTPS")
        return value.rstrip("/")

    @model_validator(mode="after")
    def require_order_service_token_outside_development(self):
        if self.environment != "development" and self.order_service_token.get_secret_value() == "local_dev_order_wallet_token_change_me":
            raise ValueError("ORDER_SERVICE_TOKEN must be configured outside development")
        return self