from pydantic import Field
from typing import Literal

from common.settings import ServiceSettings


class AgentSettings(ServiceSettings):
    """Configuration for the platform assistant.

    The language model is optional by design: without a key the service still
    answers from the deterministic engine, so the feature never disappears just
    because credentials are missing or the provider is unreachable.
    """

    service_name: str = Field(default="agent-service", min_length=1, max_length=100)

    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=20.0, gt=0)
    llm_max_output_tokens: int = Field(default=700, ge=64, le=4096)

    # Quota tiers: free=10/day, pro=100/day, vip=1000/day, unlimited=no limit
    free_daily_query_limit: int = Field(default=10, ge=1)
    pro_daily_query_limit: int = Field(default=100, ge=1)
    vip_daily_query_limit: int = Field(default=1000, ge=1)

    # Role -> tier mapping
    role_tier: dict[str, Literal["free", "pro", "vip", "unlimited"]] = Field(
        default_factory=lambda: {
            "trader": "free",
            "pro": "pro",
            "vip": "vip",
            "admin": "unlimited",
            "unlimited": "unlimited",
        }
    )

    redis_url: str = Field(default="redis://redis:6379/0")

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key.strip())

    def get_daily_limit(self, role: str) -> int | None:
        """Return the daily query limit for a role, or None for unlimited."""
        tier = self.role_tier.get(role, "free")
        if tier == "unlimited":
            return None
        if tier == "vip":
            return self.vip_daily_query_limit
        if tier == "pro":
            return self.pro_daily_query_limit
        return self.free_daily_query_limit
