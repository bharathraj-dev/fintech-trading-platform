from pydantic import Field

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

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key.strip())
