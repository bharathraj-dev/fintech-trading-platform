"""Authorization tests: no anonymous or cross-tenant access to money or orders.

Each test states the attack it exercises. Failures here mean an attacker could
read another trader's data, move another trader's funds, or reach an internal
endpoint with an ordinary user token.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from database.models import AuthSession

PROTECTED_REQUESTS = [
    (
        "wallet-service",
        "post",
        "/api/wallet/deposits",
        {"asset": "USD", "amount": "10.00", "idempotency_key": "k"},
    ),
    (
        "wallet-service",
        "post",
        "/api/wallet/withdrawals",
        {"asset": "USD", "amount": "10.00", "idempotency_key": "k"},
    ),
    ("wallet-service", "get", "/api/wallet/balances", None),
    ("wallet-service", "get", "/api/wallet/transactions", None),
    ("order-service", "get", "/api/orders", None),
    ("order-service", "post", "/api/orders", {}),
    ("user-service", "get", "/api/users/me", None),
    ("user-service", "get", "/api/users/me/kyc", None),
    ("ledger-service", "get", "/api/ledger/accounts", None),
    ("ledger-service", "get", "/api/ledger/entries", None),
    ("ledger-service", "get", "/api/ledger/audit", None),
    (
        "ledger-service",
        "post",
        "/api/ledger/transactions",
        {
            "reference_type": "manual",
            "reference_id": "forged",
            "entries": [
                {"ledger_account_id": str(uuid4()), "asset": "USD", "amount": "1", "direction": "debit"},
                {"ledger_account_id": str(uuid4()), "asset": "USD", "amount": "1", "direction": "credit"},
            ],
        },
    ),
]


@pytest.mark.parametrize(("service_name", "method", "path", "body"), PROTECTED_REQUESTS)
def test_protected_endpoints_reject_anonymous_callers(services, service_name, method, path, body):
    response = services[service_name].request(method.upper(), path, json=body)
    assert response.status_code == 401, f"{service_name} {path} -> {response.status_code}"


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer not-a-jwt",
        "Bearer " + "a" * 40,
        "Basic dXNlcjpwYXNz",
        "Bearer",
    ],
)
def test_malformed_credentials_are_rejected(services, authorization):
    response = services["wallet-service"].get(
        "/api/wallet/balances", headers={"Authorization": authorization}
    )
    assert response.status_code == 401


def test_token_signed_by_an_untrusted_key_is_rejected(services, token_manager, register):
    """A token minted with an attacker-controlled key must not authenticate."""
    from common.crypto import TokenManager
    from common.settings import ServiceSettings

    rogue = TokenManager(
        # pydantic-settings fills database_url from the environment; pyright cannot see it.
        ServiceSettings(auth_allow_ephemeral_keys=True, environment="development")  # pyright: ignore[reportCallIssue]
    )
    headers, user = register()
    claims = token_manager.decode(headers["Authorization"][7:])

    forged, _ = rogue.issue(UUID(claims["sub"]), UUID(claims["jti"]))
    assert forged != headers["Authorization"][7:]

    response = services["wallet-service"].get(
        "/api/wallet/balances", headers={"Authorization": f"Bearer {forged}"}
    )
    assert response.status_code == 401, "signature must be verified against the trusted key"


def test_logout_revokes_the_presented_token(services, register):
    headers, _ = register()
    wallet = services["wallet-service"]

    assert wallet.get("/api/wallet/balances", headers=headers).status_code == 200

    logout = services["auth-service"].post("/api/auth/logout", headers=headers)
    assert logout.status_code == 204

    replay = wallet.get("/api/wallet/balances", headers=headers)
    assert replay.status_code == 401


def test_expired_auth_session_is_rejected(services, register, token_manager, db_session):
    headers, _ = register()
    claims = token_manager.decode(headers["Authorization"][7:])

    auth_session = db_session.get(AuthSession, UUID(claims["jti"]))
    assert auth_session is not None
    # ck_auth_sessions_expiry requires expires_at > issued_at, so age the whole session.
    auth_session.issued_at = datetime.now(timezone.utc) - timedelta(days=10)
    auth_session.expires_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_session.commit()

    response = services["wallet-service"].get("/api/wallet/balances", headers=headers)
    assert response.status_code == 401


def test_inactive_user_loses_access(services, register, db_session):
    from database.models import User

    headers, user = register()
    assert services["wallet-service"].get("/api/wallet/balances", headers=headers).status_code == 200

    record = db_session.get(User, UUID(user["id"]))
    record.status = "suspended"
    db_session.commit()

    response = services["wallet-service"].get("/api/wallet/balances", headers=headers)
    assert response.status_code == 401


def test_user_cannot_read_or_cancel_another_users_order(
    services, register, fund, instrument_factory, order_client_factory, balance
):
    owner_headers, _ = register()
    attacker_headers, _ = register()
    fund(owner_headers, "100000.00")
    order_client_factory(owner_headers)

    order_service = services["order-service"]
    placed = order_service.post(
        "/api/orders",
        json={
            "instrument_id": str(instrument_factory()),
            "side": "buy",
            "type": "limit",
            "time_in_force": "GTC",
            "quantity": "0.5",
            "limit_price": "60000.00",
        },
        headers=owner_headers,
    )
    assert placed.status_code == 201, placed.text
    order_id = placed.json()["id"]

    assert (
        order_service.get(f"/api/orders/{order_id}", headers=attacker_headers).status_code == 404
    )
    assert (
        order_service.post(
            f"/api/orders/{order_id}/cancel", headers=attacker_headers
        ).status_code
        == 404
    )
    # The owner's funds must still be locked: the attacker's cancel did nothing.
    available, locked = balance(owner_headers)
    assert (available, locked) == (Decimal("70000.00"), Decimal("30000.00"))


def test_user_cannot_reserve_funds_against_another_users_account(
    services, register, fund, balance
):
    """Order reservations are service-to-service, so possession of a user token —
    even the victim's own — must not be enough to move anyone's funds."""
    victim_headers, victim = register()
    fund(victim_headers, "50000.00")

    for headers in (victim_headers, {}):
        response = services["wallet-service"].post(
            "/api/wallet/order-reservations",
            json={
                "order_id": str(uuid4()),
                "account_id": victim["id"],
                "side": "buy",
                "base_asset": "BTC",
                "quote_asset": "USD",
                "quantity": "0.1",
                "reservation_price": "50000.00",
                "idempotency_key": f"attack_{uuid4().hex}",
            },
            headers=headers,
        )
        assert response.status_code == 403
        assert response.json()["detail"] == "Order service authentication required"

    available, locked = balance(victim_headers)
    assert (available, locked) == (Decimal("50000.00"), Decimal("0")), "victim funds were moved"


def _reserve(wallet, headers, account_id, amount, asset="USD"):
    reservation_id = uuid4()
    response = wallet.post(
        "/api/wallet/reservations",
        json={
            "reservation_id": str(reservation_id),
            "account_id": account_id,
            "asset": asset,
            "amount": amount,
            "reason": "security test",
            "idempotency_key": f"res_{uuid4().hex}",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return reservation_id


def test_user_cannot_release_another_users_reservation(
    services, register, fund, wallet_account_id, balance
):
    """A victim's lock must not be releasable into the attacker's account."""
    wallet = services["wallet-service"]
    victim_headers, _ = register()
    attacker_headers, _ = register()
    fund(victim_headers, "10000.00")
    fund(attacker_headers, "10000.00")

    victim_account = wallet_account_id(victim_headers)
    attacker_account = wallet_account_id(attacker_headers)

    victim_reservation = _reserve(wallet, victim_headers, victim_account, "5000.00")
    # The attacker holds a lock of the same size, so only ownership can stop them.
    _reserve(wallet, attacker_headers, attacker_account, "5000.00")

    response = wallet.post(
        f"/api/wallet/reservations/{victim_reservation}/release",
        json={
            "reservation_id": str(victim_reservation),
            "account_id": attacker_account,
            "idempotency_key": f"steal_{uuid4().hex}",
        },
        headers=attacker_headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "RESERVATION_FORBIDDEN"

    victim_available, victim_locked = balance(victim_headers)
    assert (victim_available, victim_locked) == (
        Decimal("5000.00000000"),
        Decimal("5000.00000000"),
    )
    attacker_available, attacker_locked = balance(attacker_headers)
    assert (attacker_available, attacker_locked) == (
        Decimal("5000.00000000"),
        Decimal("5000.00000000"),
    )


def test_user_cannot_commit_another_users_reservation(
    services, register, fund, wallet_account_id
):
    wallet = services["wallet-service"]
    victim_headers, _ = register()
    attacker_headers, _ = register()
    fund(victim_headers, "10000.00")
    fund(attacker_headers, "10000.00")

    victim_reservation = _reserve(
        wallet, victim_headers, wallet_account_id(victim_headers), "5000.00"
    )
    attacker_account = wallet_account_id(attacker_headers)

    response = wallet.post(
        f"/api/wallet/reservations/{victim_reservation}/commit",
        json={
            "reservation_id": str(victim_reservation),
            "debit_account_id": attacker_account,
            "debit_asset": "USD",
            "debit_amount": "5000.00",
            "credit_account_id": attacker_account,
            "credit_asset": "USD",
            "credit_amount": "5000.00",
            "fee_amount": "0",
            "idempotency_key": f"steal_commit_{uuid4().hex}",
        },
        headers=attacker_headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "RESERVATION_FORBIDDEN"


@pytest.mark.parametrize("headers_for", ["none", "user", "wrong_token"])
def test_admin_credit_requires_the_internal_service_token(services, register, headers_for):
    wallet = services["wallet-service"]
    user_headers, user = register()

    headers = {}
    if headers_for == "user":
        headers = dict(user_headers)
    elif headers_for == "wrong_token":
        headers = {"X-Internal-Service-Token": "guess"}

    response = wallet.post(
        "/api/wallet/admin/credits",
        json={
            "user_id": user["id"],
            "asset": "USD",
            "amount": "1000.00",
            "idempotency_key": f"admin_{uuid4().hex}",
        },
        headers=headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INTERNAL_SERVICE_REQUIRED"


def test_admin_credit_succeeds_with_the_internal_service_token(services, register, internal_headers):
    wallet = services["wallet-service"]
    user_headers, user = register()

    response = wallet.post(
        "/api/wallet/admin/credits",
        json={
            "user_id": user["id"],
            "asset": "USD",
            "amount": "1000.00",
            "idempotency_key": f"admin_{uuid4().hex}",
        },
        headers=internal_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["direction"] == "admin_credit"


@pytest.mark.parametrize("headers_for", ["none", "user", "wrong_token"])
def test_kyc_review_requires_the_internal_service_token(services, register, headers_for):
    user_service = services["user-service"]
    user_headers, user = register()

    headers = {}
    if headers_for == "user":
        headers = dict(user_headers)
    elif headers_for == "wrong_token":
        headers = {"X-Internal-Service-Token": "guess"}

    response = user_service.post(
        f"/api/users/{user['id']}/kyc/review",
        json={"status": "verified"},
        headers=headers,
    )
    assert response.status_code == 403

    assert user_service.get("/api/users/me", headers=user_headers).json()["kyc_status"] == (
        "unverified"
    )


def test_user_cannot_self_verify_kyc(services, register):
    """Only the internal review endpoint may move KYC to ``verified``."""
    user_service = services["user-service"]
    headers, _ = register()

    smuggled = user_service.patch(
        "/api/users/me", json={"kyc_status": "verified"}, headers=headers
    )
    assert smuggled.status_code == 200
    assert smuggled.json()["kyc_status"] == "unverified"

    submitted = user_service.post(
        "/api/users/me/kyc",
        json={
            "legal_name": "Ada Lovelace",
            "date_of_birth": "1990-01-01",
            "country": "GB",
            "document_type": "passport",
            "document_number": "P1234567",
        },
        headers=headers,
    )
    assert submitted.status_code == 201, submitted.text

    status = user_service.get("/api/users/me", headers=headers)
    assert status.json()["kyc_status"] == "pending"


def test_ledger_account_lists_are_scoped_to_the_caller(services, register, fund):
    """One trader must never see another trader's ledger accounts or entries."""
    ledger = services["ledger-service"]
    alice_headers, alice = register()
    bob_headers, bob = register()
    fund(alice_headers, "1000.00")
    fund(bob_headers, "1000.00")

    accounts = ledger.get("/api/ledger/accounts", headers=alice_headers)
    assert accounts.status_code == 200, accounts.text
    codes = [item["account_code"] for item in accounts.json()]
    assert codes, "the caller's deposit must create ledger accounts"
    assert all(code.startswith(f"user:{alice['id']}:") for code in codes)
    assert not any(bob["id"] in code for code in codes)

    entries = ledger.get("/api/ledger/entries", headers=alice_headers)
    assert entries.status_code == 200, entries.text
    alice_account_ids = {item["id"] for item in accounts.json()}
    assert all(item["ledger_account_id"] in alice_account_ids for item in entries.json())


def test_user_cannot_post_ledger_entries_against_system_accounts(services, register, fund, db_session):
    """The ledger of record must not be writable against system accounts by a user."""
    from database.models import LedgerAccount

    ledger = services["ledger-service"]
    headers, user = register()
    fund(headers, "1000.00")

    owned = db_session.scalar(
        select(LedgerAccount.id).where(
            LedgerAccount.account_code == f"user:{user['id']}:USD:available"
        )
    )
    system_account = db_session.scalar(
        select(LedgerAccount.id).where(LedgerAccount.account_code == "system:external:USD")
    )
    assert owned is not None and system_account is not None

    response = ledger.post(
        "/api/ledger/transactions",
        json={
            "reference_type": "manual",
            "reference_id": "forged",
            "entries": [
                {
                    "ledger_account_id": str(owned),
                    "asset": "USD",
                    "amount": "1000000",
                    "direction": "debit",
                },
                {
                    "ledger_account_id": str(system_account),
                    "asset": "USD",
                    "amount": "1000000",
                    "direction": "credit",
                },
            ],
        },
        headers=headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "LEDGER_ACCOUNT_FORBIDDEN"


def test_user_cannot_create_a_ledger_account_outside_their_namespace(services, register):
    ledger = services["ledger-service"]
    headers, user = register()

    forbidden = ledger.post(
        "/api/ledger/accounts",
        json={"account_code": "system:fees:USD", "asset": "USD", "account_type": "revenue"},
        headers=headers,
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "ACCOUNT_NAMESPACE_FORBIDDEN"

    allowed = ledger.post(
        "/api/ledger/accounts",
        json={
            "account_code": f"user:{user['id']}:USD:savings",
            "asset": "USD",
            "account_type": "asset",
        },
        headers=headers,
    )
    assert allowed.status_code == 201, allowed.text


def test_kyc_document_number_is_masked(services, register):
    user_service = services["user-service"]
    headers, _ = register()

    submitted = user_service.post(
        "/api/users/me/kyc",
        json={
            "legal_name": "Alan Turing",
            "date_of_birth": "1982-06-23",
            "country": "GB",
            "document_type": "passport",
            "document_number": "SECRET-9911",
        },
        headers=headers,
    )
    assert submitted.status_code == 201, submitted.text
    body = submitted.json()
    assert body["kyc_status"] == "pending"
    assert body["submission"]["document_last4"] == "9911"
    assert "SECRET" not in str(body)

    history = user_service.get("/api/users/me/kyc", headers=headers)
    assert history.status_code == 200
    assert history.json()["submission"]["document_last4"] == "9911"
    assert "SECRET" not in history.text
