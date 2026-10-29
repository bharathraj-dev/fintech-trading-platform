from pydantic import Field, SecretStr, model_validator

from common.settings import ServiceSettings


DEVELOPMENT_ORDER_SERVICE_TOKEN = "local_dev_order_wallet_token_change_me"


class SettlementSettings(ServiceSettings):
    """Configuration for the fill-settlement worker.

    The worker is a background loop rather than a request handler: it polls the
    settlement queue, so the intervals here decide how quickly a fill turns into
    moved money and an updated position.
    """

    service_name: str = Field(default="settlement-service", min_length=1, max_length=100)

    wallet_service_url: str = Field(default="http://wallet-service:8000", min_length=1)
    portfolio_grpc_target: str = Field(default="portfolio-service:50054", min_length=1)
    order_service_token: SecretStr = SecretStr(DEVELOPMENT_ORDER_SERVICE_TOKEN)

    settlement_enabled: bool = True
    settlement_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    settlement_batch_size: int = Field(default=25, ge=1, le=500)
    settlement_max_attempts: int = Field(default=8, ge=1, le=100)
    settlement_backoff_base_seconds: float = Field(default=2.0, gt=0, le=600)
    settlement_backoff_max_seconds: float = Field(default=300.0, gt=0, le=3600)
    # How long a claimed record stays invisible to other workers. It has to cover
    # the two downstream calls, otherwise a slow wallet could get the same fill
    # claimed twice (harmless, both calls are idempotent, but wasteful).
    settlement_lease_seconds: int = Field(default=60, ge=5, le=3600)
    settlement_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    @model_validator(mode="after")
    def require_internal_token_outside_development(self):
        if self.environment != "development" and self.order_service_token.get_secret_value() == DEVELOPMENT_ORDER_SERVICE_TOKEN:
            raise ValueError("ORDER_SERVICE_TOKEN must be configured outside development")
        return self
