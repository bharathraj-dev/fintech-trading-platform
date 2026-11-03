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
    # No mail transport exists in this deployment, so a reset or verification token
    # can only reach its owner if the caller is handed it in the response. That is
    # fine on a laptop and is a credential leak anywhere else, hence the flag.
    auth_expose_action_tokens: bool = False
    auth_allow_ephemeral_keys: bool = False
    order_service_token: SecretStr | None = None
    require_kyc_for_trading: bool = False

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.startswith(("postgresql+psycopg://", "postgresql://")):
            raise ValueError("DATABASE_URL must use PostgreSQL")
        return value


@lru_cache(maxsize=1)
def get_settings() -> ServiceSettings:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    return ServiceSettings()  # pyright: ignore[reportCallIssue]