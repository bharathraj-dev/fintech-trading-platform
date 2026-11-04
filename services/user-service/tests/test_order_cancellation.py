"""The call user-service makes to empty an account's book before closing it.

These tests stay in-process: the transport is replaced, so they run without a live
order-service. They cover the contract the deletion route relies on - which URL and
credential are used, how many orders came back, and that every failure mode becomes
``OrderCancellationError`` instead of a silently successful deletion.
"""

from uuid import uuid4

import httpx
import pytest

from app.orders import OrderCancellationError, cancel_open_orders


def test_it_posts_the_account_with_the_service_token(monkeypatch):
    captured = {}
    user_id = uuid4()

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers, timeout=timeout)
        return httpx.Response(200, json={"cancelled": ["one", "two"], "failed": []})

    monkeypatch.setattr(httpx, "post", fake_post)

    count = cancel_open_orders(
        base_url="http://order-service:8000/",
        service_token="service-token",
        user_id=user_id,
        timeout=7.5,
    )

    assert count == 2
    assert captured["url"] == "http://order-service:8000/api/orders/internal/cancel-open"
    assert captured["json"] == {"user_id": str(user_id)}
    assert captured["headers"] == {"X-Internal-Service-Token": "service-token"}
    assert captured["timeout"] == 7.5


def test_no_open_orders_is_success(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(200, json={"cancelled": [], "failed": []}),
    )

    assert (
        cancel_open_orders(
            base_url="http://order-service:8000",
            service_token="service-token",
            user_id=uuid4(),
            timeout=10.0,
        )
        == 0
    )


def test_a_failed_order_aborts_the_deletion(monkeypatch):
    order_id = uuid4()
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={
                "cancelled": [],
                "failed": [
                    {
                        "order_id": str(order_id),
                        "code": "MATCHING_UNAVAILABLE",
                        "message": "matching-engine could not cancel this order",
                    }
                ],
            },
        ),
    )

    with pytest.raises(OrderCancellationError) as caught:
        cancel_open_orders(
            base_url="http://order-service:8000",
            service_token="service-token",
            user_id=uuid4(),
            timeout=10.0,
        )

    assert str(order_id) in str(caught.value)
    assert "matching-engine" in str(caught.value)


def test_a_refused_request_aborts_the_deletion(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(401, json={"detail": "Internal service authentication required"}),
    )

    with pytest.raises(OrderCancellationError):
        cancel_open_orders(
            base_url="http://order-service:8000",
            service_token="wrong-token",
            user_id=uuid4(),
            timeout=10.0,
        )


def test_an_unreachable_service_aborts_the_deletion(monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", fake_post)

    with pytest.raises(OrderCancellationError):
        cancel_open_orders(
            base_url="http://order-service:8000",
            service_token="service-token",
            user_id=uuid4(),
            timeout=10.0,
        )


def test_an_unreadable_body_aborts_the_deletion(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(200, content=b"not json"),
    )

    with pytest.raises(OrderCancellationError):
        cancel_open_orders(
            base_url="http://order-service:8000",
            service_token="service-token",
            user_id=uuid4(),
            timeout=10.0,
        )
