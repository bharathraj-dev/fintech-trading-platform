from pydantic import Field, SecretStr, model_validator

from common.settings import ServiceSettings


DEVELOPMENT_ORDER_SERVICE_TOKEN = "local_dev_order_wallet_token_change_me"


class PortfolioSettings(ServiceSettings):
    wallet_service_url: str = Field(default="http://wallet-service:8000", min_length=1)
    market_service_url: str = Field(default="http://market-service:8000", min_length=1)
    grpc_port: int = Field(default=50054, ge=1024, le=65535)
    # This service always configures the token, so narrowing the Optional base field is intended.
    order_service_token: SecretStr = SecretStr(DEVELOPMENT_ORDER_SERVICE_TOKEN)  # pyright: ignore[reportIncompatibleVariableOverride]
    market_data_max_age_seconds: int = Field(default=5, ge=1, le=300)
    reconciliation_enabled: bool = True
    reconciliation_interval_seconds: int = Field(default=300, ge=30, le=86400)
    reconciliation_repair: bool = True

    @model_validator(mode="after")
    def require_internal_token_outside_development(self):
        if self.environment != "development" and self.order_service_token.get_secret_value() == DEVELOPMENT_ORDER_SERVICE_TOKEN:
            raise ValueError("ORDER_SERVICE_TOKEN must be configured outside development")
        return self