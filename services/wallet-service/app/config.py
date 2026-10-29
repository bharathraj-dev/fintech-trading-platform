from decimal import Decimal

from pydantic import Field, SecretStr, model_validator

from common.settings import ServiceSettings


DEVELOPMENT_ORDER_SERVICE_TOKEN = "local_dev_order_wallet_token_change_me"


class WalletSettings(ServiceSettings):
    order_service_token: SecretStr = SecretStr(DEVELOPMENT_ORDER_SERVICE_TOKEN)
    maximum_deposit_amount: Decimal = Field(default=Decimal("1000000"), gt=0)
    maximum_withdrawal_amount: Decimal = Field(default=Decimal("1000000"), gt=0)
    # Withdrawals at or above this amount are held for operator review. The default
    # of zero reviews every withdrawal; raise it to auto-approve smaller amounts.
    withdrawal_approval_threshold: Decimal = Field(default=Decimal("0"), ge=0)

    @model_validator(mode="after")
    def require_configured_order_token_outside_development(self):
        if self.environment != "development" and self.order_service_token.get_secret_value() == DEVELOPMENT_ORDER_SERVICE_TOKEN:
            raise ValueError("ORDER_SERVICE_TOKEN must be configured outside development")
        return self