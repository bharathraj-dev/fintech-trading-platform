"""The identity-verification boundary, tested without a vendor or a database.

The callback is the only place an unauthenticated caller can mark an account
verified, so these tests pin the property that matters: a decision is applied only
when the HMAC of the exact body matches. Everything else - which vendor, how its
payload is shaped - is deliberately behind this boundary.
"""

import hashlib
import hmac

import httpx
import pytest

from common.kyc import (
    ManualKycProvider,
    WebhookKycProvider,
    KycApplication,
    KycProviderError,
    KycWebhookError,
    build_kyc_provider,
    decision_from_payload,
    verify_signature,
)
from common.settings import ServiceSettings

SECRET = "whsec_test"


def _settings(**overrides) -> ServiceSettings:
    values = {"database_url": "postgresql+psycopg://fintech_app:pw@postgres:5432/fintech"}
    values.update(overrides)
    return ServiceSettings(**values)


def _application() -> KycApplication:
    return KycApplication(
        submission_id="11111111-1111-1111-1111-111111111111",
        user_id="22222222-2222-2222-2222-222222222222",
        legal_name="Ada Lovelace",
        date_of_birth="1815-12-10",
        country="GB",
        document_type="passport",
        document_number="123456789",
    )


def _sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class _Recorder:
    def __init__(self, response: httpx.Response | None = None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict, dict]] = []

    def post(self, url: str, *, headers: dict, json: dict) -> httpx.Response:
        self.calls.append((url, headers, json))
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


def test_manual_provider_is_the_default_and_does_not_call_out():
    provider = build_kyc_provider(_settings())

    assert isinstance(provider, ManualKycProvider)
    provider.submit(_application())
    with pytest.raises(KycWebhookError, match="manual"):
        provider.parse_webhook(b"{}", None)


def test_webhook_provider_requires_an_endpoint_and_a_secret():
    with pytest.raises(ValueError, match="KYC_ENDPOINT"):
        build_kyc_provider(_settings(kyc_provider="webhook", kyc_webhook_secret=SECRET))

    with pytest.raises(ValueError, match="KYC_WEBHOOK_SECRET"):
        build_kyc_provider(_settings(kyc_provider="webhook", kyc_endpoint="https://kyc.example/submit"))


def test_unknown_provider_is_rejected_at_the_settings_boundary():
    with pytest.raises(ValueError, match="KYC_PROVIDER"):
        _settings(kyc_provider="persona")


def test_empty_optional_kyc_endpoint_is_omitted():
    assert _settings(kyc_endpoint="").kyc_endpoint is None


def test_webhook_provider_posts_the_application_with_the_api_key():
    recorder = _Recorder(response=httpx.Response(201, json={"id": "vendor_1"}))
    provider = WebhookKycProvider(
        endpoint="https://kyc.example/submit",
        api_key="key_test",
        webhook_secret=SECRET,
        client=recorder,
    )

    provider.submit(_application())

    url, headers, payload = recorder.calls[0]
    assert url == "https://kyc.example/submit"
    assert headers["Authorization"] == "Bearer key_test"
    assert payload["submission_id"] == "11111111-1111-1111-1111-111111111111"
    assert payload["document_number"] == "123456789"


def test_webhook_provider_wraps_a_transport_failure():
    provider = WebhookKycProvider(
        endpoint="https://kyc.example/submit",
        api_key=None,
        webhook_secret=SECRET,
        client=_Recorder(error=httpx.ConnectError("no route")),
    )

    with pytest.raises(KycProviderError, match="request failed"):
        provider.submit(_application())


def test_webhook_provider_wraps_a_rejected_application():
    provider = WebhookKycProvider(
        endpoint="https://kyc.example/submit",
        api_key=None,
        webhook_secret=SECRET,
        client=_Recorder(response=httpx.Response(422)),
    )

    with pytest.raises(KycProviderError, match="422"):
        provider.submit(_application())


def test_a_valid_signature_is_accepted():
    body = b'{"submission_id":"11111111-1111-1111-1111-111111111111","status":"verified"}'

    verify_signature(SECRET.encode(), body, _sign(body))


def test_the_sha256_prefix_vendors_use_is_accepted():
    body = b'{"submission_id":"x","status":"rejected"}'

    verify_signature(SECRET.encode(), body, f"sha256={_sign(body)}")


def test_a_missing_or_wrong_signature_is_rejected():
    body = b'{"submission_id":"x","status":"verified"}'

    with pytest.raises(KycWebhookError, match="missing signature"):
        verify_signature(SECRET.encode(), body, None)
    with pytest.raises(KycWebhookError, match="does not match"):
        verify_signature(SECRET.encode(), body, _sign(body, secret="wrong"))


def test_a_tampered_body_invalidates_the_signature():
    original = b'{"submission_id":"x","status":"rejected"}'
    tampered = b'{"submission_id":"x","status":"verified"}'

    with pytest.raises(KycWebhookError):
        verify_signature(SECRET.encode(), tampered, _sign(original))


def test_parse_webhook_returns_the_decision():
    body = b'{"submission_id":"11111111-1111-1111-1111-111111111111","status":"rejected","reason":"blurred document"}'
    provider = WebhookKycProvider(
        endpoint="https://kyc.example/submit",
        api_key=None,
        webhook_secret=SECRET,
        client=_Recorder(),
    )

    decision = provider.parse_webhook(body, _sign(body))

    assert decision is not None
    assert decision.status == "rejected"
    assert decision.reason == "blurred document"


def test_payload_validation_rejects_anything_that_is_not_a_decision():
    with pytest.raises(KycWebhookError, match="submission_id"):
        decision_from_payload({"status": "verified"})
    with pytest.raises(KycWebhookError, match="status"):
        decision_from_payload({"submission_id": "x", "status": "maybe"})
    with pytest.raises(KycWebhookError, match="object"):
        decision_from_payload(["not", "an", "object"])
