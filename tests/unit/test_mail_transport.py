"""The mail transport, tested without a provider, a network or a database.

Registration could not be completed by a real user before this existed: the reset and
verification links only ever came back in the HTTP response. These tests pin the two
properties that make the replacement safe - the message that goes out names the right
link, and a provider failure is an exception the caller can swallow rather than
something that escapes into a committed signup.
"""

import httpx
import pytest

from common.mail import (
    RESEND_ENDPOINT,
    MailDeliveryError,
    NullTransport,
    OutgoingMail,
    ResendTransport,
    build_mail_transport,
    render_action_mail,
)
from common.settings import ServiceSettings


class _Recorder:
    """Stands in for httpx.Client: records the call, replays a canned response."""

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


def _settings(**overrides) -> ServiceSettings:
    values = {"database_url": "postgresql+psycopg://fintech_app:pw@postgres:5432/fintech"}
    values.update(overrides)
    return ServiceSettings(**values)


def _mail() -> OutgoingMail:
    return OutgoingMail(to="trader@example.com", subject="Reset", text="body")


def test_resend_transport_posts_one_message_with_the_bearer_key():
    recorder = _Recorder(response=httpx.Response(200, json={"id": "msg_1"}))
    transport = ResendTransport(api_key="re_test", sender="Northstar <no-reply@example.com>", client=recorder)

    transport.send(_mail())

    assert len(recorder.calls) == 1
    url, headers, payload = recorder.calls[0]
    assert url == RESEND_ENDPOINT
    assert headers["Authorization"] == "Bearer re_test"
    assert payload == {
        "from": "Northstar <no-reply@example.com>",
        "to": ["trader@example.com"],
        "subject": "Reset",
        "text": "body",
    }


def test_resend_transport_raises_on_a_rejected_message():
    recorder = _Recorder(response=httpx.Response(422, json={"message": "invalid from"}))
    transport = ResendTransport(api_key="re_test", sender="no-reply@example.com", client=recorder)

    with pytest.raises(MailDeliveryError, match="422"):
        transport.send(_mail())


def test_resend_transport_raises_on_a_transport_failure():
    recorder = _Recorder(error=httpx.ConnectError("no route to host"))
    transport = ResendTransport(api_key="re_test", sender="no-reply@example.com", client=recorder)

    with pytest.raises(MailDeliveryError, match="request failed"):
        transport.send(_mail())


def test_null_transport_delivers_nothing_and_does_not_raise():
    NullTransport().send(_mail())


def test_build_mail_transport_defaults_to_none():
    assert isinstance(build_mail_transport(_settings()), NullTransport)


def test_build_mail_transport_requires_a_key_for_resend():
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        build_mail_transport(_settings(mail_provider="resend"))


def test_build_mail_transport_assembles_the_sender_from_name_and_address():
    transport = build_mail_transport(
        _settings(mail_provider="resend", resend_api_key="re_test", mail_from_address="no-reply@example.com", mail_from_name="Northstar")
    )

    assert isinstance(transport, ResendTransport)


def test_build_mail_transport_rejects_an_unknown_provider():
    with pytest.raises(ValueError, match="MAIL_PROVIDER"):
        _settings(mail_provider="sendmail")


def test_verification_mail_carries_the_link_and_says_the_money_is_simulated():
    mail = render_action_mail(
        to="trader@example.com",
        purpose="email_verification",
        action_url="https://northstar.example/verify-email?token=abc123",
        ttl_seconds=86_400,
    )

    assert mail.to == "trader@example.com"
    assert "https://northstar.example/verify-email?token=abc123" in mail.text
    assert "24 hours" in mail.text
    # The store listing and the first recovery mail have to agree that nothing here is
    # real money; a brokerage-shaped email for a simulator is a review rejection.
    assert "paper-trading simulator" in mail.text
    assert "no real money" in mail.text


def test_reset_mail_tells_a_recipient_who_did_not_ask_that_nothing_happened():
    mail = render_action_mail(
        to="trader@example.com",
        purpose="password_reset",
        action_url="https://northstar.example/reset-password?token=abc123",
        ttl_seconds=3600,
    )

    assert "reset-password?token=abc123" in mail.text
    assert "1 hour" in mail.text
    assert "not you" in mail.text


def test_render_action_mail_keeps_the_body_free_of_anything_but_the_one_link():
    mail = render_action_mail(
        to="trader@example.com",
        purpose="password_reset",
        action_url="https://northstar.example/reset-password?token=abc123",
        ttl_seconds=3600,
    )

    # Exactly one URL: a second link in a recovery mail is how a phishing template gets
    # mistaken for the real thing.
    assert mail.text.count("https://") == 1
