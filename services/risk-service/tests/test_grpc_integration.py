import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import grpc
import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from database.config import DatabaseSettings
from database.models import (
    AuthSession,
    Balance,
    Instrument,
    IdempotencyKey,
    RiskDecision,
    RiskPolicy,
    WalletAccount,
)
from database.session import create_database_engine
pytest.importorskip("generated.risk_pb2", reason="run `make gen-proto` first")
from generated import market_pb2, matching_pb2, risk_pb2, risk_pb2_grpc


@pytest.mark.skipif(os.getenv("RUN_RISK_GRPC_INTEGRATION") != "1", reason="requires the running Compose stack")
def test_grpc_risk_check_uses_auth_wallet_policy_and_idempotency():
    # Runs inside the Compose network, where the service answers on its own name; no
    # gRPC port is published to the host.
    channel = grpc.insecure_channel("risk-service:50051")
    grpc.channel_ready_future(channel).result(timeout=5)
    stub = risk_pb2_grpc.RiskServiceStub(channel)

    with pytest.raises(grpc.RpcError) as unauthenticated:
        stub.CheckOrder(risk_pb2.RiskCheckRequest(), timeout=5)
    assert unauthenticated.value.code() == grpc.StatusCode.UNAUTHENTICATED

    unique_id = uuid4().hex
    registration = httpx.post(
        "http://auth-service:8000/api/auth/register",
        json={
            "username": f"risk_{unique_id[:16]}",
            "email": f"risk_{unique_id}@example.com",
            "password": "RiskTestPassword42",
        },
        timeout=15,
    )
    assert registration.status_code == 201, registration.text
    token = registration.json()["access_token"]
    user_id = UUID(registration.json()["user"]["id"])
    instrument_id = uuid4()
    wallet_account_id = uuid4()
    idempotency_key = f"risk-test-{unique_id}"
    engine = create_database_engine(DatabaseSettings())

    try:
        with Session(engine) as session, session.begin():
            session.add(
                Instrument(
                    id=instrument_id,
                    symbol=f"RT{unique_id[:8].upper()}",
                    base_asset="SIM",
                    quote_asset="USD",
                    venue="SIMULATED",
                    price_increment=Decimal("0.0100"),
                    quantity_increment=Decimal("0.0100"),
                    minimum_order_quantity=Decimal("0.0100"),
                    maximum_order_quantity=Decimal("100.0000"),
                    status="active",
                )
            )
            session.flush()
            session.add(
                WalletAccount(
                    id=wallet_account_id,
                    user_id=user_id,
                    asset="USD",
                    status="active",
                )
            )
            session.flush()
            session.add(
                Balance(
                    wallet_account_id=wallet_account_id,
                    available=Decimal("500.0000"),
                    locked=Decimal("0.0000"),
                )
            )
            session.add(
                RiskPolicy(
                    id=uuid4(),
                    user_id=user_id,
                    instrument_id=instrument_id,
                    maximum_leverage=Decimal("2.0000"),
                    maximum_drawdown=Decimal("0.2000"),
                    maximum_position_value=Decimal("1000.0000"),
                    maximum_order_value=Decimal("500.0000"),
                    trading_enabled=True,
                    policy_version="integration-v1",
                    effective_at=datetime.now(timezone.utc),
                )
            )

        now = datetime.now(timezone.utc)
        request = risk_pb2.RiskCheckRequest(
            request_id=unique_id,
            account_id=str(user_id),
            mark_price=market_pb2.DecimalValue(value="100.0000", scale=4),
            account_equity=market_pb2.DecimalValue(value="1000.0000", scale=4),
            available_margin=market_pb2.DecimalValue(value="500.0000", scale=4),
            current_exposure=market_pb2.DecimalValue(value="100.0000", scale=4),
            current_drawdown=market_pb2.DecimalValue(value="0.0000", scale=4),
            idempotency_key=idempotency_key,
            correlation_id=unique_id,
        )
        request.order.order_id = str(uuid4())
        request.order.client_order_id = unique_id
        request.order.account_id = str(user_id)
        request.order.instrument_id = str(instrument_id)
        request.order.side = matching_pb2.ORDER_SIDE_BUY
        request.order.type = matching_pb2.ORDER_TYPE_MARKET
        request.order.time_in_force = matching_pb2.TIME_IN_FORCE_GTC
        request.order.quantity.CopyFrom(market_pb2.DecimalValue(value="1.0000", scale=4))
        request.order.idempotency_key = idempotency_key
        request.order.submitted_at.FromDatetime(now)
        request.market_data_at.FromDatetime(now)

        metadata = (("authorization", f"Bearer {token}"),)
        policy = stub.GetRiskPolicy(
            risk_pb2.RiskPolicyRequest(account_id=str(user_id), instrument_id=str(instrument_id)),
            metadata=metadata,
            timeout=10,
        )
        assert policy.maximum_leverage.value == "2.0000"
        assert policy.policy_version == "integration-v1"

        response = stub.CheckOrder(request, metadata=metadata, timeout=10)
        assert response.decision == risk_pb2.RISK_DECISION_APPROVED
        assert response.required_margin.value == "50.0000"
        assert response.policy_version == "integration-v1"

        replay = stub.CheckOrder(request, metadata=metadata, timeout=10)
        assert replay == response

        retry = risk_pb2.RiskCheckRequest.FromString(request.SerializeToString())
        retry.request_id = f"{unique_id}-retry"
        retry.correlation_id = f"{unique_id}-retry"
        retry.market_data_at.FromDatetime(now + timedelta(seconds=1))
        retry_response = stub.CheckOrder(retry, metadata=metadata, timeout=10)
        assert retry_response == response

        changed_request = risk_pb2.RiskCheckRequest.FromString(request.SerializeToString())
        changed_request.order.quantity.value = "2.0000"
        duplicate = stub.CheckOrder(changed_request, metadata=metadata, timeout=10)
        assert duplicate.decision == risk_pb2.RISK_DECISION_REJECTED
        assert duplicate.failure_code == risk_pb2.RISK_FAILURE_CODE_DUPLICATE_REQUEST

        with Session(engine) as session, session.begin():
            balance = session.get(Balance, wallet_account_id)
            assert balance is not None
            balance.available = Decimal("49.9999")

        insufficient_funds = risk_pb2.RiskCheckRequest.FromString(request.SerializeToString())
        insufficient_funds.request_id = f"{unique_id}-funds"
        insufficient_funds.idempotency_key = f"{idempotency_key}-funds"
        insufficient_funds.order.order_id = str(uuid4())
        insufficient_funds.order.client_order_id = f"{unique_id}-funds"
        insufficient_funds.order.idempotency_key = f"{idempotency_key}-funds"
        rejection = stub.CheckOrder(insufficient_funds, metadata=metadata, timeout=10)
        assert rejection.decision == risk_pb2.RISK_DECISION_REJECTED
        assert rejection.failure_code == risk_pb2.RISK_FAILURE_CODE_INSUFFICIENT_MARGIN

        with Session(engine) as session:
            decision = session.scalar(
                select(RiskDecision).where(
                    RiskDecision.user_id == user_id,
                    RiskDecision.reason_code == "RISK_FAILURE_CODE_INSUFFICIENT_MARGIN",
                )
            )
            assert decision is not None
    finally:
        # Runs against the shared dev database, so every row this test created has to go.
        # The `User` is the exception: it is registered through the auth API, and
        # `audit_events` is append-only by trigger (trg_audit_events_append_only) while its
        # foreign key to `users` is NO ACTION. The user therefore cannot be deleted once it
        # has authenticated, so the row stays; everything that used to show up on the live
        # market board (`risk_*` accounts and `RT*` instruments) is still removed here.
        with engine.begin() as connection:
            connection.execute(delete(RiskDecision).where(RiskDecision.user_id == user_id))
            connection.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id))
            connection.execute(delete(RiskPolicy).where(RiskPolicy.user_id == user_id))
            connection.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
            connection.execute(delete(WalletAccount).where(WalletAccount.user_id == user_id))
            connection.execute(delete(Instrument).where(Instrument.id == instrument_id))
        engine.dispose()
        channel.close()