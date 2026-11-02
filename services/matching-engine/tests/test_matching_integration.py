import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import grpc
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from database.config import DatabaseSettings
from database.models import (
    Execution,
    Instrument,
    MatchingCancelRequest,
    MatchingExecutionEvent,
    MatchingOrder,
    MatchingSequence,
    Order,
    PortfolioAppliedExecution,
    PortfolioRiskState,
    Position,
    User,
)
from database.session import create_database_engine
pytest.importorskip("generated.matching_pb2", reason="run `make gen-proto` first")
from generated import matching_pb2, matching_pb2_grpc


@pytest.mark.skipif(os.getenv("RUN_MATCHING_INTEGRATION") != "1", reason="requires the running Compose stack")
def test_matching_partial_fill_replay_cancel_and_fok():
    # Runs inside the Compose network, where the engine answers on its service name;
    # no gRPC port is published to the host.
    channel = grpc.insecure_channel("matching-engine:50053")
    grpc.channel_ready_future(channel).result(timeout=5)
    stub = matching_pb2_grpc.MatchingServiceStub(channel)
    service_metadata = (("x-internal-service-token", os.environ["ORDER_SERVICE_TOKEN"]),)
    engine = create_database_engine(DatabaseSettings())
    user_id = uuid4()
    taker_user_id = uuid4()
    instrument_id = uuid4()
    maker_order_id = uuid4()
    second_maker_order_id = uuid4()
    taker_order_id = uuid4()
    fok_order_id = uuid4()
    day_order_id = uuid4()
    self_trade_order_id = uuid4()
    suffix = uuid4().hex[:10].upper()

    try:
        with Session(engine) as session, session.begin():
            # Maker and taker are different accounts: a book cannot cross an order
            # against another order from the same account any more.
            session.add(
                User(
                    id=user_id,
                    username=f"match_{suffix.lower()}",
                    email=f"match-{suffix.lower()}@example.com",
                    status="active",
                )
            )
            session.add(
                User(
                    id=taker_user_id,
                    username=f"match2_{suffix.lower()}",
                    email=f"match2-{suffix.lower()}@example.com",
                    status="active",
                )
            )
            session.flush()
            session.add(
                Instrument(
                    id=instrument_id,
                    symbol=f"M{suffix}",
                    base_asset="SIM",
                    quote_asset="USD",
                    venue="SIMULATED",
                    price_increment=Decimal("0.01000000"),
                    quantity_increment=Decimal("0.01000000"),
                    minimum_order_quantity=Decimal("0.01000000"),
                    maximum_order_quantity=Decimal("1000.00000000"),
                    status="active",
                )
            )
            for order_id, client_id, side, quantity, owner in (
                (maker_order_id, f"maker-{suffix}", "sell", Decimal("1.00000000"), user_id),
                (second_maker_order_id, f"maker2-{suffix}", "sell", Decimal("2.00000000"), user_id),
                (taker_order_id, f"taker-{suffix}", "buy", Decimal("2.00000000"), taker_user_id),
                (fok_order_id, f"fok-{suffix}", "buy", Decimal("10.00000000"), taker_user_id),
                (day_order_id, f"day-{suffix}", "buy", Decimal("1.00000000"), taker_user_id),
            ):
                session.add(
                    Order(
                        id=order_id,
                        user_id=owner,
                        instrument_id=instrument_id,
                        client_order_id=client_id,
                        side=side,
                        order_type="limit",
                        time_in_force="gtc",
                        quantity=quantity,
                        limit_price=Decimal("100.00000000"),
                        state="pending_submission",
                    )
                )

        maker = matching_pb2.OrderRequest(
            order_id=str(maker_order_id),
            client_order_id=f"maker-{suffix}",
            account_id=str(user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_SELL,
            type=matching_pb2.ORDER_TYPE_LIMIT,
            time_in_force=matching_pb2.TIME_IN_FORCE_GTC,
            idempotency_key=f"maker-key-{suffix}",
        )
        maker.quantity.value = "1.00000000"
        maker.quantity.scale = 8
        maker.limit_price.value = "100.00000000"
        maker.limit_price.scale = 8
        maker_response = stub.SubmitOrder(maker, metadata=service_metadata, timeout=10)
        assert maker_response.status.state == matching_pb2.ORDER_STATE_ACCEPTED

        second_maker = matching_pb2.OrderRequest.FromString(maker.SerializeToString())
        second_maker.order_id = str(second_maker_order_id)
        second_maker.client_order_id = f"maker2-{suffix}"
        second_maker.idempotency_key = f"maker2-key-{suffix}"
        second_maker.quantity.value = "2.00000000"
        second_maker_response = stub.SubmitOrder(second_maker, metadata=service_metadata, timeout=10)
        assert second_maker_response.status.state == matching_pb2.ORDER_STATE_ACCEPTED

        # The maker buys at its own ask: the book must refuse the whole order rather
        # than fill it against the same account, and must leave the resting orders alone.
        self_trade = matching_pb2.OrderRequest(
            order_id=str(self_trade_order_id),
            client_order_id=f"self-{suffix}",
            account_id=str(user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY,
            type=matching_pb2.ORDER_TYPE_LIMIT,
            time_in_force=matching_pb2.TIME_IN_FORCE_GTC,
            idempotency_key=f"self-key-{suffix}",
        )
        self_trade.quantity.value = "1.00000000"
        self_trade.quantity.scale = 8
        self_trade.limit_price.value = "100.00000000"
        self_trade.limit_price.scale = 8
        blocked = stub.SubmitOrder(self_trade, metadata=service_metadata, timeout=10)
        assert blocked.status.state == matching_pb2.ORDER_STATE_REJECTED
        assert blocked.status.rejection_code == "SELF_TRADE_PREVENTED"
        assert len(blocked.status.fills) == 0
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Execution).where(Execution.order_id == self_trade_order_id)) == 0
            maker_order = session.get(MatchingOrder, maker_order_id)
            assert maker_order is not None
            assert maker_order.state == "accepted"
            assert maker_order.remaining_quantity == Decimal("1.00000000")
        assert (
            stub.GetOrder(
                matching_pb2.GetOrderRequest(order_id=str(second_maker_order_id), account_id=str(user_id)),
                metadata=service_metadata,
                timeout=5,
            ).state
            == matching_pb2.ORDER_STATE_ACCEPTED
        )

        taker = matching_pb2.OrderRequest(
            order_id=str(taker_order_id),
            client_order_id=f"taker-{suffix}",
            account_id=str(taker_user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY,
            type=matching_pb2.ORDER_TYPE_LIMIT,
            time_in_force=matching_pb2.TIME_IN_FORCE_IOC,
            idempotency_key=f"taker-key-{suffix}",
        )
        taker.quantity.value = "2.00000000"
        taker.quantity.scale = 8
        taker.limit_price.value = "100.00000000"
        taker.limit_price.scale = 8
        taker_response = stub.SubmitOrder(taker, metadata=service_metadata, timeout=10)
        assert taker_response.status.state == matching_pb2.ORDER_STATE_FILLED
        assert len(taker_response.status.fills) == 2
        assert [fill.price.value for fill in taker_response.status.fills] == ["100.00000000", "100.00000000"]
        assert [fill.match_sequence for fill in taker_response.status.fills] == [1, 2]

        replay = stub.SubmitOrder(taker, metadata=service_metadata, timeout=10)
        assert replay.status.fills[0].execution_id == taker_response.status.fills[0].execution_id

        maker_status = stub.GetOrder(
            matching_pb2.GetOrderRequest(order_id=str(second_maker_order_id), account_id=str(user_id)),
            metadata=service_metadata,
            timeout=5,
        )
        assert maker_status.state == matching_pb2.ORDER_STATE_PARTIALLY_FILLED
        assert maker_status.remaining_quantity.value == "1.00000000"
        with Session(engine) as session:
            maker_filled = session.scalar(select(func.sum(Execution.quantity)).where(Execution.order_id == maker_order_id))
            maker2_filled = session.scalar(select(func.sum(Execution.quantity)).where(Execution.order_id == second_maker_order_id))
            assert maker_filled == Decimal("1.00000000")
            assert maker2_filled == Decimal("1.00000000")

        cancel_key = f"cancel-{suffix}"
        cancel_request = matching_pb2.CancelOrderRequest(
            order_id=str(second_maker_order_id), account_id=str(user_id), idempotency_key=cancel_key
        )
        cancelled = stub.CancelOrder(cancel_request, metadata=service_metadata, timeout=5)
        assert cancelled.status.state == matching_pb2.ORDER_STATE_CANCELLED
        assert stub.CancelOrder(cancel_request, metadata=service_metadata, timeout=5).status.state == matching_pb2.ORDER_STATE_CANCELLED

        fok = matching_pb2.OrderRequest(
            order_id=str(fok_order_id),
            client_order_id=f"fok-{suffix}",
            account_id=str(taker_user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY,
            type=matching_pb2.ORDER_TYPE_LIMIT,
            time_in_force=matching_pb2.TIME_IN_FORCE_FOK,
            idempotency_key=f"fok-key-{suffix}",
        )
        fok.quantity.value = "10.00000000"
        fok.quantity.scale = 8
        fok.limit_price.value = "100.00000000"
        fok.limit_price.scale = 8
        rejected = stub.SubmitOrder(fok, metadata=service_metadata, timeout=5)
        assert rejected.status.state == matching_pb2.ORDER_STATE_REJECTED
        with Session(engine) as session:
            execution_count = session.scalar(select(func.count()).select_from(Execution).where(Execution.order_id == fok_order_id))
            replay_events = session.scalars(
                select(MatchingExecutionEvent).where(MatchingExecutionEvent.order_id == taker_order_id)
            ).all()
            assert execution_count == 0
            assert len(replay_events) >= 3
            second_maker = session.get(MatchingOrder, second_maker_order_id)
            assert second_maker is not None
            assert second_maker.state == "cancelled"

        day_order = matching_pb2.OrderRequest(
            order_id=str(day_order_id),
            client_order_id=f"day-{suffix}",
            account_id=str(taker_user_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY,
            type=matching_pb2.ORDER_TYPE_LIMIT,
            time_in_force=matching_pb2.TIME_IN_FORCE_DAY,
            idempotency_key=f"day-key-{suffix}",
        )
        day_order.quantity.value = "1.00000000"
        day_order.quantity.scale = 8
        day_order.limit_price.value = "50.00000000"
        day_order.limit_price.scale = 8
        day_response = stub.SubmitOrder(day_order, metadata=service_metadata, timeout=5)
        assert day_response.status.state == matching_pb2.ORDER_STATE_ACCEPTED
        with Session(engine) as session, session.begin():
            persisted_day = session.get(MatchingOrder, day_order_id)
            assert persisted_day is not None
            persisted_day.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        for _ in range(30):
            expired = stub.GetOrder(
                matching_pb2.GetOrderRequest(order_id=str(day_order_id), account_id=str(taker_user_id)),
                metadata=service_metadata,
                timeout=3,
            )
            if expired.state == matching_pb2.ORDER_STATE_EXPIRED:
                break
            time.sleep(0.1)
        assert expired.state == matching_pb2.ORDER_STATE_EXPIRED
    finally:
        with engine.begin() as connection:
            order_ids = [maker_order_id, second_maker_order_id, taker_order_id, fok_order_id, day_order_id, self_trade_order_id]
            connection.execute(delete(Execution).where(Execution.order_id.in_(order_ids)))
            connection.execute(delete(MatchingExecutionEvent).where(MatchingExecutionEvent.order_id.in_(order_ids)))
            connection.execute(delete(MatchingSequence).where(MatchingSequence.instrument_id == instrument_id))
            connection.execute(delete(MatchingCancelRequest).where(MatchingCancelRequest.order_id.in_(order_ids)))
            connection.execute(delete(MatchingOrder).where(MatchingOrder.order_id.in_(order_ids)))
            connection.execute(delete(Order).where(Order.id.in_(order_ids)))
            # Portfolio applies the fills this test produced, and `positions` is the one
            # table that references instruments without ON DELETE CASCADE.
            connection.execute(delete(Position).where(Position.instrument_id == instrument_id))
            connection.execute(delete(Instrument).where(Instrument.id == instrument_id))
            accounts = [user_id, taker_user_id]
            connection.execute(delete(PortfolioAppliedExecution).where(PortfolioAppliedExecution.account_id.in_(accounts)))
            connection.execute(delete(PortfolioRiskState).where(PortfolioRiskState.account_id.in_(accounts)))
            connection.execute(delete(User).where(User.id.in_(accounts)))
        engine.dispose()
        channel.close()