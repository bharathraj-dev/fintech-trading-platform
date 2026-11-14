from types import SimpleNamespace
from uuid import uuid4

import pytest

pytest.importorskip("generated.risk_pb2", reason="run `make gen-proto` first")
from generated import risk_pb2

from app.risk_service import RiskServiceServicer


class FakeContext:
    def abort(self, code, details):
        raise RuntimeError(f"{code}: {details}")


class _Begin:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, decision, order):
        self.decision = decision
        self.order = order

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def begin(self):
        return _Begin()

    def get(self, model, ident, with_for_update=False):
        name = getattr(model, "__name__", "")
        if name == "RiskDecision" and self.decision is not None and self.decision.id == ident:
            return self.decision
        if name == "Order" and self.order is not None and self.order.id == ident:
            return self.order
        return None


class FakeFactory:
    def __init__(self, decision, order):
        self.session = FakeSession(decision, order)

    def __call__(self):
        return self.session


def make_servicer(decision, order, user_id):
    servicer = RiskServiceServicer(
        FakeFactory(decision, order),
        token_manager=object(),
        wallet_service_url="http://wallet-service:8000",
        market_data_max_age_seconds=5,
    )
    servicer._authenticate = lambda context: (user_id, "token")
    return servicer


def make_request(decision_id, user_id, order_id):
    return risk_pb2.LinkOrderDecisionRequest(
        decision_id=str(decision_id),
        account_id=str(user_id),
        order_id=str(order_id),
        idempotency_key="link-1",
        correlation_id="corr-1",
    )


def test_links_an_approved_decision_to_its_order():
    user_id, decision_id, order_id = uuid4(), uuid4(), uuid4()
    decision = SimpleNamespace(id=decision_id, user_id=user_id, decision="approved", order_id=None)
    order = SimpleNamespace(id=order_id, user_id=user_id, risk_decision_id=None)

    response = make_servicer(decision, order, user_id).LinkOrderDecision(
        make_request(decision_id, user_id, order_id), FakeContext()
    )

    assert response.linked is True
    assert decision.order_id == order_id
    assert order.risk_decision_id == decision_id


def test_refuses_to_link_a_rejected_decision():
    user_id, decision_id, order_id = uuid4(), uuid4(), uuid4()
    decision = SimpleNamespace(id=decision_id, user_id=user_id, decision="rejected", order_id=None)
    order = SimpleNamespace(id=order_id, user_id=user_id, risk_decision_id=None)

    response = make_servicer(decision, order, user_id).LinkOrderDecision(
        make_request(decision_id, user_id, order_id), FakeContext()
    )

    assert response.linked is False
    assert response.failure_code == "RISK_DECISION_NOT_APPROVED"
    assert order.risk_decision_id is None


def test_refuses_a_decision_for_another_account():
    owner_id, user_id, decision_id, order_id = uuid4(), uuid4(), uuid4(), uuid4()
    decision = SimpleNamespace(id=decision_id, user_id=owner_id, decision="approved", order_id=None)
    order = SimpleNamespace(id=order_id, user_id=user_id, risk_decision_id=None)

    with pytest.raises(RuntimeError, match="PERMISSION_DENIED"):
        make_servicer(decision, order, user_id).LinkOrderDecision(
            make_request(decision_id, owner_id, order_id), FakeContext()
        )
