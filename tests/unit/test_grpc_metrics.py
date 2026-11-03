"""The gRPC-only services are invisible to Prometheus unless the interceptor counts them.

These tests drive the interceptor directly: no server, no port, no database. What they pin is
the part that silently rots — that a call is counted once, under the method the proto declares,
and with the status the client actually saw.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, cast

import grpc
import pytest

from common.grpc_metrics import GrpcMetrics

METHOD = "/fintech.trading.v1.RiskService/CheckOrder"


@dataclass
class CallDetails:
    """grpc.HandlerCallDetails is a protocol: method and metadata are all it promises."""

    method: str
    invocation_metadata: tuple[tuple[str, str], ...] = ()


def details(method: str = METHOD) -> grpc.HandlerCallDetails:
    """A protocol cannot be instantiated, so the double is cast into its shape."""
    return cast(grpc.HandlerCallDetails, CallDetails(method=method))


class FakeContext:
    """The only part of grpc.ServicerContext the interceptor reads."""

    def __init__(self, code: grpc.StatusCode = grpc.StatusCode.OK) -> None:
        self._code = code

    def code(self) -> grpc.StatusCode:
        return self._code


def _call(metrics: GrpcMetrics, behaviour: Callable[[Any, Any], Any], context: FakeContext) -> Any:
    interceptor = metrics.interceptor()
    handler = grpc.unary_unary_rpc_method_handler(behaviour)
    wrapped = interceptor.intercept_service(lambda _details: handler, details())
    assert wrapped is not None
    unary = wrapped.unary_unary
    assert unary is not None
    return unary("request", cast(grpc.ServicerContext, context))


def _stream(
    metrics: GrpcMetrics, behaviour: Callable[[Any, Any], Iterator[Any]], context: FakeContext
) -> list[Any]:
    interceptor = metrics.interceptor()
    handler = grpc.unary_stream_rpc_method_handler(behaviour)
    wrapped = interceptor.intercept_service(lambda _details: handler, details())
    assert wrapped is not None
    streaming = wrapped.unary_stream
    assert streaming is not None
    return list(streaming("request", cast(grpc.ServicerContext, context)))


def test_an_accepted_call_is_counted_under_its_method_name():
    metrics = GrpcMetrics("risk-service")

    assert _call(metrics, lambda _request, _context: "decision", FakeContext()) == "decision"

    text = metrics.render()
    assert f'grpc_requests_total{{service="risk-service",method="{METHOD}",status="OK"}} 1' in text
    assert f'grpc_request_duration_seconds_count{{service="risk-service",method="{METHOD}"}} 1' in text
    assert 'grpc_requests_in_flight{service="risk-service"} 0' in text


def test_a_refusal_is_counted_with_the_status_the_client_saw():
    """context.abort raises a bare exception, so the code has to come from the context.

    Reading the exception's type would have labelled every refusal UNKNOWN and made the
    PERMISSION_DENIED rate invisible.
    """
    metrics = GrpcMetrics("risk-service")

    def refuse(_request, _context):
        raise RuntimeError("refused")

    with pytest.raises(RuntimeError):
        _call(metrics, refuse, FakeContext(grpc.StatusCode.PERMISSION_DENIED))

    assert 'status="PERMISSION_DENIED"} 1' in metrics.render()


def test_an_unexplained_failure_is_unknown_rather_than_ok():
    metrics = GrpcMetrics("risk-service")

    def blow_up(_request, _context):
        raise RuntimeError("unexpected")

    with pytest.raises(RuntimeError):
        _call(metrics, blow_up, FakeContext(grpc.StatusCode.OK))

    text = metrics.render()
    assert 'status="UNKNOWN"} 1' in text
    assert 'status="OK"} 1' not in text


def test_a_streamed_reply_is_counted_once_when_the_stream_ends():
    metrics = GrpcMetrics("market-service")

    def frames(_request, _context):
        yield 1
        yield 2

    assert _stream(metrics, frames, FakeContext()) == [1, 2]

    text = metrics.render()
    assert f'grpc_requests_total{{service="market-service",method="{METHOD}",status="OK"}} 1' in text
    assert 'grpc_requests_in_flight{service="market-service"} 0' in text


def test_the_registry_labels_every_sample_with_its_service():
    metrics = GrpcMetrics("matching-engine")

    text = metrics.render()

    assert 'service_up{service="matching-engine"} 1' in text
    assert "# TYPE grpc_requests_total counter" in text


def test_health_probes_are_left_out_of_the_counters():
    """Compose probes every 10s; counting the probes would mask a real traffic change."""
    metrics = GrpcMetrics("portfolio-service")
    handler = grpc.unary_unary_rpc_method_handler(lambda _request, _context: "SERVING")

    wrapped = metrics.interceptor().intercept_service(
        lambda _details: handler, details("/grpc.health.v1.Health/Check")
    )

    assert wrapped is handler
    # The HELP/TYPE preamble is always rendered; no sample line may accompany it.
    assert "grpc_requests_total{" not in metrics.render()
