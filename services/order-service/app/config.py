from pydantic import Field, SecretStr
from common.settings import ServiceSettings


class OrderSettings(ServiceSettings):
    service_name: str = "order-service"
    risk_grpc_target: str = Field(default="risk-service:50051")
    matching_grpc_target: str = Field(default="matching-engine:50053")
    portfolio_grpc_target: str = Field(default="portfolio-service:50054")
    wallet_service_url: str = Field(default="http://wallet-service:8000")
    market_service_url: str = Field(default="http://market-service:8000")
    # This service always configures the token, so narrowing the Optional base field is intended.
    order_service_token: SecretStr = Field(default=SecretStr("local_dev_order_wallet_token_change_me"))  # pyright: ignore[reportIncompatibleVariableOverride]
    # Off by default: the gate needs a risk policy per user and instrument, and a
    # missing policy makes risk-service refuse every order. Turning it on is a
    # deliberate operator decision, not something a restart should change.
    enable_risk_check: bool = Field(default=False)
    enable_matching_engine: bool = Field(default=True)
    # The engine expires and rejects orders on its own; this pass copies those terminal
    # states back and releases the reservations still attached to them. Deliberately not
    # the portfolio's RECONCILIATION_* knobs: funds stay locked until this runs, so it is
    # tuned faster than position reconciliation.
    order_reconciliation_enabled: bool = Field(default=True)
    order_reconciliation_interval_seconds: int = Field(default=60, ge=10, le=86400)
