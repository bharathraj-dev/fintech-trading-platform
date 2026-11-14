from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(min_length=1)
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=10, ge=0, le=100)
    database_pool_timeout: int = Field(default=30, ge=1, le=300)
    database_pool_recycle: int = Field(default=1800, ge=60, le=86400)
    database_connect_timeout: int = Field(default=10, ge=1, le=120)
    service_name: str = Field(default="service", min_length=1, max_length=100)
    log_level: str = Field(default="INFO", min_length=1, max_length=20)
    environment: str = Field(default="development", min_length=1)
    jwt_private_key: SecretStr | None = None
    jwt_public_key: str | None = None
    jwt_private_key_file: str | None = None
    jwt_public_key_file: str | None = None
    jwt_issuer: str = Field(default="fintech-trading-platform", min_length=1)
    jwt_audience: str = Field(default="fintech-trading-platform-client", min_length=1)
    jwt_access_token_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    # A refresh token outlives the fifteen-minute access token it replaces; thirty
    # days is the window a closed browser is allowed to reopen inside.
    jwt_refresh_token_ttl_seconds: int = Field(default=2_592_000, ge=3600, le=7_776_000)
    auth_reset_token_ttl_seconds: int = Field(default=3600, ge=300, le=86_400)
    auth_verification_token_ttl_seconds: int = Field(default=86_400, ge=300, le=604_800)
    # With MAIL_PROVIDER=none a reset or verification token can only reach its owner
    # if the caller is handed it in the response. That is fine on a laptop and is a
    # credential leak anywhere else, hence the flag. Any deployment that can send mail
    # leaves it false.
    auth_expose_action_tokens: bool = False
    # Outbound mail. 'none' is the shipped behaviour: nothing is delivered, and the
    # signup flow cannot complete for a real user. 'resend' posts to the Resend HTTP
    # API with the single key below.
    mail_provider: str = Field(default="none", min_length=1, max_length=20)
    resend_api_key: SecretStr | None = None
    mail_from_address: str = Field(default="no-reply@northstar.example", min_length=3)
    mail_from_name: str = Field(default="Northstar Paper Trading", min_length=1)
    # The origin a browser can actually open. Reset and verification links are built
    # against it, so it is the public URL, not an internal service hostname.
    app_public_url: str = Field(default="http://localhost:3000", min_length=1)
    auth_allow_ephemeral_keys: bool = False
    order_service_token: SecretStr | None = None
    # Account deletion asks order-service to cancel the account's resting orders. The
    # default is the Compose service name; a deployment that splits the services sets
    # the address it can actually reach.
    order_service_url: str = Field(default="http://order-service:8000", min_length=1)
    order_service_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    require_kyc_for_trading: bool = False
    # Outbound identity verification. 'manual' queues a submission for the admin
    # console. 'webhook' posts it to KYC_ENDPOINT and accepts signed callbacks; the
    # endpoint is expected to be an adapter in front of a vendor, not a vendor URL.
    kyc_provider: str = Field(default="manual", min_length=1, max_length=20)
    kyc_endpoint: str | None = None
    kyc_api_key: SecretStr | None = None
    kyc_webhook_secret: SecretStr | None = None
    kyc_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.startswith(("postgresql+psycopg://", "postgresql://")):
            raise ValueError("DATABASE_URL must use PostgreSQL")
        return value

    @field_validator("mail_provider")
    @classmethod
    def validate_mail_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"none", "resend"}:
            raise ValueError("MAIL_PROVIDER must be 'none' or 'resend'")
        return normalized

    @field_validator("app_public_url")
    @classmethod
    def validate_app_public_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("APP_PUBLIC_URL must be an absolute http(s) URL")
        return normalized

    @field_validator("order_service_url")
    @classmethod
    def validate_order_service_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("ORDER_SERVICE_URL must be an absolute http(s) URL")
        return normalized

    @field_validator("kyc_provider")
    @classmethod
    def validate_kyc_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"manual", "webhook"}:
            raise ValueError("KYC_PROVIDER must be 'manual' or 'webhook'")
        return normalized

    @field_validator("kyc_endpoint")
    @classmethod
    def validate_kyc_endpoint(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().rstrip("/")
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("KYC_ENDPOINT must be an absolute http(s) URL")
        return normalized


@lru_cache(maxsize=1)
def get_settings() -> ServiceSettings:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    return ServiceSettings()  # pyright: ignore[reportCallIssue]