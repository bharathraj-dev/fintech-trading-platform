"""Settlement worker behaviour without a database.

The queue statements are exercised end to end against the Compose stack; these
tests pin the policy that surrounds them: what gets called in what order, when a
failure is retried, and when a record is retired instead of looping forever.
"""

from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from app.clients import SettlementError, WalletClient
from app.config import SettlementSettings
from app.settler import SettlementJob, SettlementRunner


def build_settings(**overrides) -> SettlementSettings:
    values = {
        "database_url": "postgresql+psycopg://fintech_app:unused@localhost:5432/fintech",
        "environment": "development",
        "settlement_batch_size": 10,
        "settlement_max_attempts": 3,
        "settlement_backoff_base_seconds": 2.0,
        "settlement_backoff_max_seconds": 30.0,
    }
    values.update(overrides)
    return SettlementSettings(**values)


def build_job(**overrides) -> SettlementJob:
    values = {
        "execution_id": uuid4(),
        "order_id": uuid4(),
        "reservation_id": uuid4(),
        "account_id": uuid4(),
        "instrument_id": uuid4(),
        "side": "buy",
        "quantity": Decimal("2.50000000"),
        "price": Decimal("101.25000000"),
        "fee": Decimal("0"),
        "fee_asset": None,
        "quote_asset": "USD",
        "base_asset": "BTC",
        "correlation_id": "corr-1",
        "attempts": 1,
    }
    values.update(overrides)
    return SettlementJob(**values)


class FakeWallet:
    def __init__(self, error: SettlementError | None = None, balances: list | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error
        self.balances = balances or []

    def consume(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"state": "consumed", "balances": self.balances}


class FakePortfolio:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error

    def apply_execution(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"applied": True}


class QueueRunner(SettlementRunner):
    """Runner with the database replaced by in-memory bookkeeping."""

    def __init__(self, jobs, settings, wallet=None, portfolio=None) -> None:
        super().__init__(None, wallet or FakeWallet(), portfolio or FakePortfolio(), settings)
        self.jobs = {job.execution_id: job for job in jobs}
        self.discovered = 0
        self.claimed = 0
        self.settled: list = []
        self.retired: list = []
        self.rescheduled: list = []

    def discover(self) -> int:
        self.discovered += 1
        return 0

    def claim(self, limit=None):
        self.claimed += 1
        return list(self.jobs)

    def load(self, execution_id):
        return self.jobs.get(execution_id)

    def mark_settled(self, execution_id) -> None:
        self.settled.append(execution_id)

    def retire(self, execution_id, error) -> None:
        self.retired.append((execution_id, error))

    def mark_unsettled(self, job, error, *, permanent):
        state = "failed" if permanent else "pending"
        self.rescheduled.append((job.execution_id, state, error, self.backoff_delay(job.attempts)))
        return state


def test_settle_consumes_the_reservation_before_applying_the_position():
    wallet, portfolio = FakeWallet(), FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())
    job = build_job()

    runner.settle(job)

    assert len(wallet.calls) == 1
    assert wallet.calls[0]["reservation_id"] == job.reservation_id
    assert wallet.calls[0]["execution_id"] == job.execution_id
    assert wallet.calls[0]["quantity"] == job.quantity
    assert wallet.calls[0]["price"] == job.price
    assert wallet.calls[0]["fee"] == Decimal("0")
    assert len(portfolio.calls) == 1
    assert portfolio.calls[0]["side"] == "buy"
    assert portfolio.calls[0]["quote_asset"] == "USD"
    assert portfolio.calls[0]["account_id"] == job.account_id
    assert portfolio.calls[0]["instrument_id"] == job.instrument_id


def test_settle_skips_the_wallet_when_the_order_has_no_reservation():
    wallet, portfolio = FakeWallet(), FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())

    runner.settle(build_job(reservation_id=None))

    assert wallet.calls == []
    assert len(portfolio.calls) == 1


def test_settle_does_not_touch_the_portfolio_when_the_wallet_refuses():
    error = SettlementError("RESERVATION_CLOSED", "reservation released", permanent=True)
    wallet, portfolio = FakeWallet(error=error), FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())

    with pytest.raises(SettlementError):
        runner.settle(build_job())

    assert len(wallet.calls) == 1
    assert portfolio.calls == []


def test_settled_fill_forwards_the_wallet_confirmed_base_asset_level():
    wallet = FakeWallet(
        balances=[
            {"asset": "USD", "available": "1", "locked": "0", "total": "1"},
            {"asset": "BTC", "available": "4.5", "locked": "0.5", "total": "5"},
        ]
    )
    portfolio = FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())

    runner.settle(build_job(base_asset="BTC"))

    assert portfolio.calls[0]["inventory_after"] == Decimal("5")


def test_settled_fill_invents_no_level_when_the_wallet_omits_the_asset():
    wallet = FakeWallet(balances=[{"asset": "USD", "available": "1", "locked": "0", "total": "1"}])
    portfolio = FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())

    runner.settle(build_job(base_asset="BTC"))

    assert portfolio.calls[0]["inventory_after"] is None


def test_settle_without_a_reservation_sends_no_confirmed_level():
    wallet = FakeWallet(balances=[{"asset": "BTC", "available": "9", "locked": "0", "total": "9"}])
    portfolio = FakePortfolio()
    runner = SettlementRunner(None, wallet, portfolio, build_settings())

    runner.settle(build_job(reservation_id=None))

    assert wallet.calls == []
    assert portfolio.calls[0]["inventory_after"] is None


def test_backoff_grows_exponentially_and_stops_at_the_ceiling():
    runner = SettlementRunner(None, FakeWallet(), FakePortfolio(), build_settings())

    delays = [runner.backoff_delay(attempt) for attempt in range(1, 8)]

    assert delays[0] == 2.0
    assert delays[1] == 4.0
    assert delays[2] == 8.0
    assert delays == sorted(delays)
    assert max(delays) == 30.0


def test_run_once_settles_every_claimed_fill():
    job = build_job()
    runner = QueueRunner([job], build_settings())

    counts = runner.run_once()

    assert counts == {"discovered": 0, "claimed": 1, "settled": 1, "retrying": 0, "failed": 0}
    assert runner.settled == [job.execution_id]
    assert runner.rescheduled == []
    assert runner.status()["settled"] == 1


def test_record_without_context_is_retired_instead_of_looping():
    missing = uuid4()
    runner = QueueRunner([], build_settings())
    runner.jobs[missing] = None

    counts = runner.run_once()

    assert counts == {"discovered": 0, "claimed": 1, "settled": 0, "retrying": 0, "failed": 1}
    assert runner.retired == [(missing, "SETTLEMENT_CONTEXT_MISSING: order or execution row is gone")]
    assert runner.settled == []


def test_transient_failure_is_rescheduled_and_counted_as_retrying():
    error = SettlementError("WALLET_UNAVAILABLE", "connection refused", permanent=False)
    runner = QueueRunner([build_job(attempts=1)], build_settings(), wallet=FakeWallet(error=error))

    counts = runner.run_once()

    assert counts["retrying"] == 1
    assert counts["failed"] == 0
    assert counts["settled"] == 0
    execution_id, state, message, delay = runner.rescheduled[0]
    assert state == "pending"
    assert message.startswith("WALLET_UNAVAILABLE")
    assert delay == 2.0
    assert runner.settled == []


def test_permanent_failure_is_retired_immediately():
    error = SettlementError("OVERFILL", "execution exceeds reservation", permanent=True)
    runner = QueueRunner([build_job(attempts=1)], build_settings(), wallet=FakeWallet(error=error))

    counts = runner.run_once()

    assert counts["failed"] == 1
    assert counts["retrying"] == 0
    assert runner.rescheduled[0][1] == "failed"


def test_transient_failure_becomes_terminal_on_the_last_attempt():
    error = SettlementError("UNAVAILABLE", "portfolio down", permanent=False)
    runner = QueueRunner(
        [build_job(attempts=3)],
        build_settings(settlement_max_attempts=3),
        portfolio=FakePortfolio(error=error),
    )

    counts = runner.run_once()

    assert counts["failed"] == 1
    assert runner.rescheduled[0][1] == "failed"


def test_unexpected_errors_do_not_stop_the_cycle():
    boom = RuntimeError("boom")
    runner = QueueRunner([build_job()], build_settings(), portfolio=FakePortfolio(error=boom))

    counts = runner.run_once()

    assert counts["retrying"] == 1
    assert runner.rescheduled[0][2].startswith("RuntimeError: boom")


def _wallet_with(handler) -> WalletClient:
    client = WalletClient("http://wallet-service:8000", "token", 5.0)
    client.client = httpx.Client(transport=httpx.MockTransport(handler))
    return client


def _consume(client: WalletClient, reservation_id=None) -> dict:
    return client.consume(
        reservation_id=reservation_id or uuid4(),
        execution_id=uuid4(),
        quantity=Decimal("1"),
        price=Decimal("10"),
        fee=Decimal("0"),
        fee_asset=None,
        correlation_id="corr-1",
    )


def test_wallet_business_refusals_are_reported_as_permanent():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Internal-Service-Token"] == "token"
        return httpx.Response(
            409,
            json={"detail": {"code": "RESERVATION_CLOSED", "message": "Order reservation is no longer consumable"}},
        )

    client = _wallet_with(handler)
    with pytest.raises(SettlementError) as raised:
        _consume(client)
    assert raised.value.code == "RESERVATION_CLOSED"
    assert raised.value.permanent is True


def test_wallet_server_errors_stay_retryable():
    client = _wallet_with(lambda request: httpx.Response(503, text="upstream unavailable"))

    with pytest.raises(SettlementError) as raised:
        _consume(client)

    assert raised.value.permanent is False


def test_wallet_transport_errors_stay_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = _wallet_with(handler)

    with pytest.raises(SettlementError) as raised:
        _consume(client)

    assert raised.value.code == "WALLET_UNAVAILABLE"
    assert raised.value.permanent is False
