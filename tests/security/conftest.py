"""Helpers shared by the security suites.

These fixtures wrap the auth and funding endpoints so each test can state the
attack it exercises rather than repeating registration and deposit boilerplate.
"""

from decimal import Decimal
from uuid import uuid4

import pytest

INTERNAL_TOKEN = "local_dev_order_wallet_token_change_me"


@pytest.fixture()
def internal_headers():
    """Headers for service-to-service endpoints (admin credits, KYC review)."""
    return {"X-Internal-Service-Token": INTERNAL_TOKEN}


@pytest.fixture()
def register(services):
    """Create a unique active user and return ``(auth_headers, user_record)``."""
    auth = services["auth-service"]

    def _register():
        suffix = uuid4().hex[:10]
        response = auth.post(
            "/api/auth/register",
            json={
                "username": f"sec_{suffix}",
                "email": f"sec_{suffix}@example.com",
                "password": "Str0ng-Passphrase-42",
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]

    return _register


@pytest.fixture()
def fund(services):
    """Deposit into a user's account and return the funding response body."""
    wallet = services["wallet-service"]

    def _fund(headers, amount="10000.00", asset="USD"):
        response = wallet.post(
            "/api/wallet/deposits",
            json={
                "asset": asset,
                "amount": amount,
                "idempotency_key": f"sec_dep_{uuid4().hex}",
            },
            headers=headers,
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _fund


@pytest.fixture()
def balance(services):
    """Return ``(available, locked)`` for one asset, as Decimals."""
    wallet = services["wallet-service"]

    def _balance(headers, asset="USD"):
        response = wallet.get(f"/api/wallet/balances?assets={asset}", headers=headers)
        assert response.status_code == 200, response.text
        for item in response.json()["balances"]:
            if item["asset"] == asset:
                return Decimal(item["available"]), Decimal(item["locked"])
        return Decimal("0"), Decimal("0")

    return _balance


@pytest.fixture()
def wallet_account_id(services):
    """Resolve the caller's wallet-account id for an asset."""
    wallet = services["wallet-service"]

    def _account_id(headers, asset="USD"):
        response = wallet.get(f"/api/wallet/balances?assets={asset}", headers=headers)
        assert response.status_code == 200, response.text
        for item in response.json()["balances"]:
            if item["asset"] == asset:
                return item["account_id"]
        raise AssertionError(f"no {asset} wallet account for this user")

    return _account_id
