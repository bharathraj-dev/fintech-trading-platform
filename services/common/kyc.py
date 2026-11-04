"""Pluggable identity verification.

The shipped provider is ``manual``: a submission is stored and an operator decides.
That is honest for a paper-trading platform and is what the admin console reviews,
but it is not automated identity verification.

The second provider is deliberately vendor-neutral. It posts the application to an
``kyc_endpoint`` and expects a signed callback with the decision. Wiring a real
vendor means putting a thin adapter in front of its API and pointing the endpoint at
it; nothing else in this repository changes. That keeps the vendor choice - Persona,
Onfido, Stripe Identity - out of the settlement code.

Callbacks are authenticated with an HMAC-SHA256 over the raw request body. A
callback is the one place an unauthenticated caller could mark an account verified,
so a missing or wrong signature is rejected before any field is parsed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from .settings import ServiceSettings

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-KYC-Signature"
DECISIONS = frozenset({"verified", "rejected"})


class KycProviderError(RuntimeError):
    """The application could not be handed to the provider."""


class KycWebhookError(ValueError):
    """A callback is malformed or its signature does not match."""


@dataclass(frozen=True)
class KycApplication:
    submission_id: str
    user_id: str
    legal_name: str
    date_of_birth: str
    country: str
    document_type: str
    document_number: str


@dataclass(frozen=True)
class KycDecision:
    submission_id: str
    status: str
    reason: str | None = None


class KycProvider(Protocol):
    name: str

    def submit(self, application: KycApplication) -> None: ...

    def parse_webhook(self, body: bytes, signature: str | None) -> KycDecision | None: ...


class ManualKycProvider:
    """Store the submission and wait for an operator. No network, no callback."""

    name = "manual"

    def submit(self, application: KycApplication) -> None:
        logger.info("kyc submission %s queued for manual review", application.submission_id)

    def parse_webhook(self, body: bytes, signature: str | None) -> KycDecision | None:
        raise KycWebhookError("manual review does not accept provider callbacks")


class WebhookKycProvider:
    """Forward applications and verify signed decisions.

    The provider is expected to echo ``submission_id`` in its callback. We use our own
    submission id rather than the vendor's, so a callback can be matched without
    storing a second identifier on the submission row.
    """

    name = "webhook"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str | None,
        webhook_secret: str,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        if not webhook_secret:
            raise ValueError("KYC_WEBHOOK_SECRET is required by the webhook provider")
        self.endpoint = endpoint
        self.api_key = api_key
        self.webhook_secret = webhook_secret.encode()
        self.client = client or httpx.Client(timeout=timeout)

    def submit(self, application: KycApplication) -> None:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            response = self.client.post(
                self.endpoint,
                headers=headers,
                json={
                    "submission_id": application.submission_id,
                    "user_id": application.user_id,
                    "legal_name": application.legal_name,
                    "date_of_birth": application.date_of_birth,
                    "country": application.country,
                    "document_type": application.document_type,
                    "document_number": application.document_number,
                },
            )
        except httpx.HTTPError as error:
            raise KycProviderError(f"KYC provider request failed: {error}") from error
        if response.status_code >= 400:
            raise KycProviderError(f"KYC provider rejected the application with {response.status_code}")
        logger.info("kyc submission %s sent to provider", application.submission_id)

    def parse_webhook(self, body: bytes, signature: str | None) -> KycDecision | None:
        verify_signature(self.webhook_secret, body, signature)
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise KycWebhookError("callback body is not JSON") from error
        return decision_from_payload(payload)


def verify_signature(secret: bytes, body: bytes, signature: str | None) -> None:
    """Reject anything that is not an HMAC of this exact body.

    ``compare_digest`` keeps the comparison independent of where the first differing
    byte is. The optional ``sha256=`` prefix is accepted because that is how several
    vendors format the same value.
    """
    if signature is None:
        raise KycWebhookError("missing signature")
    supplied = signature.strip()
    if supplied.startswith("sha256="):
        supplied = supplied[len("sha256=") :]
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied, expected):
        raise KycWebhookError("signature does not match")


def decision_from_payload(payload: object) -> KycDecision:
    if not isinstance(payload, dict):
        raise KycWebhookError("callback body must be an object")
    submission_id = payload.get("submission_id")
    decision = payload.get("status")
    reason = payload.get("reason")
    if not isinstance(submission_id, str) or not submission_id:
        raise KycWebhookError("callback is missing submission_id")
    if decision not in DECISIONS:
        raise KycWebhookError("callback status must be 'verified' or 'rejected'")
    if reason is not None and not isinstance(reason, str):
        raise KycWebhookError("callback reason must be a string")
    return KycDecision(
        submission_id=submission_id,
        status=decision,
        reason=reason[:1000] if reason else None,
    )


def build_kyc_provider(settings: ServiceSettings) -> KycProvider:
    provider = settings.kyc_provider
    if provider == "manual":
        return ManualKycProvider()
    if provider == "webhook":
        if not settings.kyc_endpoint:
            raise ValueError("KYC_ENDPOINT is required when KYC_PROVIDER=webhook")
        secret = settings.kyc_webhook_secret
        if secret is None:
            raise ValueError("KYC_WEBHOOK_SECRET is required when KYC_PROVIDER=webhook")
        return WebhookKycProvider(
            endpoint=settings.kyc_endpoint,
            api_key=settings.kyc_api_key.get_secret_value() if settings.kyc_api_key else None,
            webhook_secret=secret.get_secret_value(),
            timeout=settings.kyc_timeout_seconds,
        )
    raise ValueError(f"Unsupported KYC_PROVIDER {provider!r}")
