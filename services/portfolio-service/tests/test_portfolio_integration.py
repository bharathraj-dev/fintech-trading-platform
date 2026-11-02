import os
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
    PortfolioAppliedExecution,
    PortfolioRiskState,
    Position,
    WalletAccount,
)
from database.session import create_database_engine
pytest.importorskip("generated.portfolio_pb2", reason="run `make gen-proto` first")
from generated import market_pb2, matching_pb2, portfolio_pb2, portfolio_pb2_grpc


@pytest.mark.skipif(os.getenv("RUN_PORTFOLIO_INTEGRATION") != "1", reason="requires the running Compose stack")
def test_portfolio_inventory_execution_replay_and_risk_snapshot():
    # Runs inside the Compose network, where the service answers on its own name; no
    # gRPC port is published to the host.
    channel = grpc.insecure_channel("portfolio-service:50054")
    grpc.channel_ready_future(channel).result(timeout=5)
    stub = portfolio_pb2_grpc.PortfolioServiceStub(channel)
    service_metadata = (("x-internal-service-token", os.environ["ORDER_SERVICE_TOKEN"]),)
    unique_id = uuid4().hex
    registration = httpx.post(
        "http://auth-service:8000/api/auth/register",
        json={
            "username": f"portfolio_{unique_id[:12]}",
            "email": f"portfolio-{unique_id}@example.com",
            "password": "PortfolioTestPassword42",
        },
        timeout=15,
    )
    assert registration.status_code == 201, registration.text
    user_id = UUID(registration.json()["user"]["id"])
    token = registration.json()["access_token"]
    user_metadata = service_metadata + (("authorization", f"Bearer {token}"),)
    engine = create_database_engine(DatabaseSettings())

    with Session(engine) as session:
        instrument = session.scalar(select(Instrument).where(Instrument.symbol == "BTC-USD"))
        assert instrument is not None
        wallet_account = WalletAccount(
            id=uuid4(),
            user_id=user_id,
            asset="USD",
            status="active",
        )
        session.add(wallet_account)
        session.flush()
        session.add(
            Balance(
                wallet_account_id=wallet_account.id,
                available=Decimal("10000.00000000"),
                locked=Decimal("0.00000000"),
            )
        )
        session.commit()
        instrument_id = instrument.id
        wallet_account_id = wallet_account.id

    snapshot = httpx.get(
        f"http://market-service:8000/api/market/snapshot/{instrument_id}", timeout=5
    )
    assert snapshot.status_code == 200
    mark_price = Decimal(snapshot.json()["last_price"])

    try:
        insufficient = stub.CheckInventory(
            portfolio_pb2.InventoryCheckRequest(
                request_id=f"inventory-{unique_id}",
                account_id=str(user_id),
                instrument_id=str(instrument_id),
                side=matching_pb2.ORDER_SIDE_SELL,
                quantity=market_pb2.DecimalValue(value="0.10000000", scale=8),
            ),
            metadata=user_metadata,
            timeout=5,
        )
        assert not insufficient.approved
        assert insufficient.failure_code == "INSUFFICIENT_INVENTORY"

        execution_id = uuid4()
        apply_request = portfolio_pb2.ApplyExecutionRequest(
            execution_id=str(execution_id),
            account_id=str(user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY,
            quote_asset="USD",
            idempotency_key=str(execution_id),
            correlation_id=unique_id,
        )
        apply_request.quantity.value = "0.10000000"
        apply_request.quantity.scale = 8
        apply_request.price.value = format(mark_price, ".8f")
        apply_request.price.scale = 8
        first = stub.ApplyExecution(apply_request, metadata=service_metadata, timeout=5)
        assert first.applied
        assert Decimal(first.position.quantity.value) == Decimal("0.10000000")

        replay = stub.ApplyExecution(apply_request, metadata=service_metadata, timeout=5)
        assert not replay.applied
        assert replay.position.quantity.value == first.position.quantity.value

        portfolio = stub.GetPortfolio(
            portfolio_pb2.GetPortfolioRequest(account_id=str(user_id)),
            metadata=user_metadata,
            timeout=10,
        )
        assert len(portfolio.positions) == 1
        assert portfolio.positions[0].instrument_id == str(instrument_id)
        assert Decimal(portfolio.positions[0].quantity.value) == Decimal("0.10000000")

        allowed_inventory = stub.CheckInventory(
            portfolio_pb2.InventoryCheckRequest(
                request_id=f"inventory-after-{unique_id}",
                account_id=str(user_id),
                instrument_id=str(instrument_id),
                side=matching_pb2.ORDER_SIDE_SELL,
                quantity=market_pb2.DecimalValue(value="0.10000000", scale=8),
            ),
            metadata=user_metadata,
            timeout=5,
        )
        assert allowed_inventory.approved

        risk_snapshot = stub.GetRiskSnapshot(
            portfolio_pb2.GetRiskSnapshotRequest(account_id=str(user_id), correlation_id=unique_id),
            metadata=user_metadata,
            timeout=10,
        )
        assert Decimal(risk_snapshot.equity.value) > Decimal("10000.00000000")
        assert Decimal(risk_snapshot.gross_exposure.value) > 0
        assert Decimal(risk_snapshot.high_water_equity.value) >= Decimal(risk_snapshot.equity.value)
        assert risk_snapshot.as_of.seconds > 0
    finally:
        with engine.begin() as connection:
            connection.execute(delete(PortfolioRiskState).where(PortfolioRiskState.account_id == user_id))
            connection.execute(delete(PortfolioAppliedExecution).where(PortfolioAppliedExecution.account_id == user_id))
            connection.execute(delete(Position).where(Position.user_id == user_id))
            connection.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
            connection.execute(delete(WalletAccount).where(WalletAccount.id == wallet_account_id))
        engine.dispose()
        channel.close()