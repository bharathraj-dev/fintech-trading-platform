"""Optional language-model layer.

Any OpenAI-compatible `/chat/completions` endpoint works, so the deployment is not
tied to one vendor. Every call is best-effort: a timeout, a 429, or a malformed
response returns `None` and the caller answers from the deterministic engine
instead of surfacing an error to the user.
"""

from __future__ import annotations

import logging

import httpx

from .config import AgentSettings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Northstar's assistant, embedded in a simulated trading platform.

Scope, strictly enforced:
- Answer only about this platform, the user's paper account, and the market in general.
- Refuse anything else in one short sentence (for example requests for real trades, legal, or medical advice).
- Never invent numbers. The ACCOUNT CONTEXT below is the only source for balances, orders, and
  prices. If a figure is not there, say it is not available.
- This is simulated money. Say so when it matters, and never imply an order moves real funds.
- Be concise: under 180 words. Use short paragraphs or dashes, and markdown is allowed.
- Encourage the Learn and History pages for anything educational.
"""


def build_context_block(
    balances: list[str],
    positions: list[str],
    orders: list[str],
    instrument: str | None,
) -> str:
    lines = ["ACCOUNT CONTEXT"]
    lines.append("Balances: " + ("; ".join(balances) if balances else "none on record"))
    lines.append("Positions: " + ("; ".join(positions) if positions else "none"))
    lines.append("Recent orders: " + ("; ".join(orders) if orders else "none"))
    lines.append("Instrument in focus: " + (instrument or "none"))
    lines.append("Data source: platform database (simulated trading, archived daily bars).")
    return "\n".join(lines)


def complete(settings: AgentSettings, context_block: str, message: str, history: list[dict[str, str]] | None = None) -> str | None:
    """Return the model's reply, or None if the model is unavailable."""
    if not settings.llm_enabled:
        return None

    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": context_block},
    ]
    if history:
        for entry in history[-10:]:
            role = entry.get("role")
            content = entry.get("content")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    payload = {
        "model": settings.llm_model,
        "max_tokens": settings.llm_max_output_tokens,
        "temperature": 0.3,
        "messages": messages,
    }
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"},
            timeout=settings.llm_timeout_seconds,
        )
        response.raise_for_status()
        choices = response.json().get("choices") or []
        if not choices:
            logger.warning("llm returned no choices")
            return None
        content = (choices[0].get("message") or {}).get("content")
        return content.strip() if isinstance(content, str) and content.strip() else None
    except (httpx.HTTPError, ValueError, KeyError) as error:
        # Falling back is the designed behaviour, not an incident.
        logger.warning("llm unavailable, using local engine: %s", error)
        return None
