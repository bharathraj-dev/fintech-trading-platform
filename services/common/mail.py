"""Outbound mail for the two things that genuinely need it: proving an address and
recovering an account.

Until now there was no mail transport anywhere in the platform, which is the reason
``AUTH_EXPOSE_ACTION_TOKENS`` exists: the only route a reset or verification token had
to its owner was the HTTP response that asked for it. That is tolerable on a laptop
and is a live credential leak anywhere else, so registration could never be finished
by a real user - the link they were supposed to click was printed to their own
browser's network log instead.

The transport is deliberately tiny. It posts one JSON object to one endpoint, it does
not template in an external service, and it never retries: an auth mail that arrives
from a retry loop is worse than one that failed, because the link in the first copy is
already spent. Callers run it after the transaction that minted the token has
committed, so a mail failure can never roll back an account or a reset.

Nothing here logs a message body or a link. The link is a bearer credential; a log
aggregator is exactly the wrong place for it.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from .settings import ServiceSettings

logger = logging.getLogger(__name__)

RESEND_ENDPOINT = "https://api.resend.com/emails"


class MailDeliveryError(RuntimeError):
    """A provider refused the message or could not be reached."""


@dataclass(frozen=True)
class OutgoingMail:
    to: str
    subject: str
    text: str


class MailTransport(Protocol):
    def send(self, mail: OutgoingMail) -> None:
        """Deliver one message, or raise `MailDeliveryError`."""


class ResendTransport:
    """Posts to the Resend HTTP API with a single server-side key.

    One hop, no template registry, no orchestration layer: the platform sends two
    messages and both bodies are built here, where they can be reviewed alongside the
    token lifetime they quote.
    """

    def __init__(
        self,
        *,
        api_key: str,
        sender: str,
        timeout: float = 5.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._sender = sender
        self._client = client or httpx.Client(timeout=httpx.Timeout(timeout, connect=2.0), follow_redirects=False)

    def send(self, mail: OutgoingMail) -> None:
        try:
            response = self._client.post(
                RESEND_ENDPOINT,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "from": self._sender,
                    "to": [mail.to],
                    "subject": mail.subject,
                    "text": mail.text,
                },
            )
        except httpx.HTTPError as error:
            # The exception text can contain the request URL but never the body, so it
            # is safe to log; the recipient is reduced to its domain for the same
            # reason an address is not a secret but a customer list is.
            raise MailDeliveryError(f"Resend request failed: {error}") from error
        if response.status_code >= 400:
            raise MailDeliveryError(f"Resend rejected the message with status {response.status_code}")
        logger.info(
            "mail.sent",
            extra={"endpoint": "resend", "result": "success"},
        )


class NullTransport:
    """No provider configured: say so, loudly, and deliver nothing.

    Warning rather than debug because a deployment that cannot send verification mail
    has a signup flow that cannot complete, and the failure is invisible to whoever
    configured it right up until a user reports that no link ever arrived.
    """

    def send(self, mail: OutgoingMail) -> None:
        logger.warning(
            "mail.undeliverable: MAIL_PROVIDER is 'none', so %s was not sent",
            mail.to.split("@")[-1] or "an address",
            extra={"endpoint": "none", "result": "failure"},
        )


def build_mail_transport(settings: ServiceSettings) -> MailTransport:
    """Resolve the configured provider once, at startup.

    A misconfigured provider fails here rather than at the first signup: an operator
    who sets ``MAIL_PROVIDER=resend`` and forgets the key gets a container that will
    not start, which is easier to notice than a queue of undelivered reset mails.
    """
    provider = settings.mail_provider.strip().lower()
    if provider == "none":
        return NullTransport()
    if provider == "resend":
        # Compose interpolates an unset variable to the empty string rather than to
        # nothing, so an empty key has to be treated as absent or the failure moves to
        # the first signup and reads as a provider outage.
        api_key = settings.resend_api_key.get_secret_value().strip() if settings.resend_api_key else ""
        if not api_key:
            raise RuntimeError("MAIL_PROVIDER=resend requires RESEND_API_KEY")
        return ResendTransport(
            api_key=api_key,
            sender=f"{settings.mail_from_name} <{settings.mail_from_address}>",
        )
    raise RuntimeError(f"Unsupported MAIL_PROVIDER {provider!r}; expected 'none' or 'resend'")


VERIFICATION_SUBJECT = "Verify your Northstar email address"
RESET_SUBJECT = "Reset your Northstar password"


def render_action_mail(*, to: str, purpose: str, action_url: str, ttl_seconds: int) -> OutgoingMail:
    """Build the body for one of the two account emails.

    Both bodies say plainly that this is a paper-trading simulator. The platform moves
    no real money, and a recovery mail is the first place a recipient could reasonably
    mistake it for a brokerage.
    """
    hours = max(1, ttl_seconds // 3600)
    if purpose == "email_verification":
        lead = (
            "Confirm this address to finish setting up your Northstar account.\n\n"
            f"{action_url}\n\n"
            f"The link stops working in {hours} hour{'s' if hours != 1 else ''}.\n\n"
        )
        subject = VERIFICATION_SUBJECT
    else:
        lead = (
            "Someone asked to reset the password on this Northstar account.\n\n"
            f"{action_url}\n\n"
            f"The link stops working in {hours} hour{'s' if hours != 1 else ''}. If this was\n"
            "not you, no action is needed: the link expires on its own and your password\n"
            "is unchanged.\n\n"
        )
        subject = RESET_SUBJECT
    footer = (
        "Northstar is a paper-trading simulator. Balances, fills and settlement are\n"
        "simulated; no real money is held, moved or at risk.\n\n"
        "This address is not monitored. Do not reply to this message.\n"
    )
    return OutgoingMail(to=to, subject=subject, text=lead + footer)
