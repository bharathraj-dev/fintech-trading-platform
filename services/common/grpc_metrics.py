"""Prometheus metrics for the gRPC-only services.

`common.metrics` instruments FastAPI request handlers, which the three gRPC-only
services cannot use: risk, matching and portfolio ship no FastAPI at all. This module
keeps to the standard library plus grpc, exposes the same Prometheus text format from a
separate listener, and counts RPCs through a server interceptor.

The label is the fully qualified method name (`/fintech.trading.v1.RiskService/CheckOrder`)
rather than the request payload, so cardinality is bounded by the proto, not by traffic.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import grpc

DEFAULT_METRICS_PORT = 9100

# Compose probes every gRPC service every ten seconds. Counting those would put a flat
# three-requests-per-probe floor under the request rate and dilute any error-rate alert,
# which is the same reason the REST registry skips its own /metrics path.
EXCLUDED_METHOD_PREFIXES: tuple[str, ...] = ("/grpc.health.v1.Health/",)

LATENCY_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)


def _status_name(code: Any) -> str:
    """The gRPC status name for a code, without relying on the enum's repr."""
    name = getattr(code, "name", None)
    if isinstance(name, str):
        return name
    return "UNKNOWN"


class GrpcMetrics:
    """Thread-safe RPC counters for one service process.

    A process-local registry is enough: Prometheus scrapes the single replica and sums.
    """

    def __init__(self, service: str) -> None:
        self.service = service
        self.started_at = time.monotonic()
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str], int] = defaultdict(int)
        self._latency_sum: dict[str, float] = defaultdict(float)
        self._latency_count: dict[str, int] = defaultdict(int)
        self._latency_buckets: dict[str, list[int]] = defaultdict(lambda: [0] * len(LATENCY_BUCKETS))
        self._inflight = 0

    def track_inflight(self, delta: int) -> None:
        with self._lock:
            self._inflight += delta

    def observe(self, method: str, status: str, duration: float) -> None:
        with self._lock:
            self._requests[(method, status)] += 1
            self._latency_sum[method] += duration
            self._latency_count[method] += 1
            bucket = self._latency_buckets[method]
            for index, bound in enumerate(LATENCY_BUCKETS):
                if duration <= bound:
                    bucket[index] += 1
                    break
            # Durations past the last bucket belong to +Inf, which render() derives from
            # the per-method count rather than storing separately.

    def render(self) -> str:
        service = self.service
        with self._lock:
            requests = dict(self._requests)
            latency_sum = dict(self._latency_sum)
            latency_count = dict(self._latency_count)
            latency_buckets = {key: list(value) for key, value in self._latency_buckets.items()}
            inflight = self._inflight
        uptime = time.monotonic() - self.started_at

        lines = [
            "# HELP service_up Always 1 while the process is serving traffic.",
            "# TYPE service_up gauge",
            f'service_up{{service="{service}"}} 1',
            "# HELP service_uptime_seconds Seconds since the metrics registry started.",
            "# TYPE service_uptime_seconds counter",
            f'service_uptime_seconds{{service="{service}"}} {uptime:.3f}',
            "# HELP grpc_requests_in_flight RPCs currently being handled.",
            "# TYPE grpc_requests_in_flight gauge",
            f'grpc_requests_in_flight{{service="{service}"}} {inflight}',
            "# HELP grpc_requests_total Completed RPCs by method and status.",
            "# TYPE grpc_requests_total counter",
        ]
        for (method, status), count in sorted(requests.items()):
            lines.append(
                f'grpc_requests_total{{service="{service}",method="{method}",status="{status}"}} {count}'
            )

        lines.extend(
            [
                "# HELP grpc_request_duration_seconds RPC latency by method.",
                "# TYPE grpc_request_duration_seconds histogram",
            ]
        )
        for method in sorted(latency_buckets):
            labels = f'service="{service}",method="{method}"'
            bucket = latency_buckets[method]
            for index, bound in enumerate(LATENCY_BUCKETS):
                lines.append(f'grpc_request_duration_seconds_bucket{{{labels},le="{bound}"}} {bucket[index]}')
            lines.append(
                f'grpc_request_duration_seconds_bucket{{{labels},le="+Inf"}} {latency_count.get(method, 0)}'
            )
            lines.append(f'grpc_request_duration_seconds_sum{{{labels}}} {latency_sum.get(method, 0.0):.6f}')
            lines.append(f'grpc_request_duration_seconds_count{{{labels}}} {latency_count.get(method, 0)}')
        return "\n".join(lines) + "\n"

    def interceptor(self) -> grpc.ServerInterceptor:
        return _MetricsInterceptor(self)

    def _finish(self, method: str, started: float, context: Any, failed: bool) -> None:
        duration = time.perf_counter() - started
        if failed:
            code = context.code() if hasattr(context, "code") else None
            status = _status_name(code)
            # abort() leaves the code at OK only when the handler raised on its own, which
            # the client sees as UNKNOWN.
            if status == "OK":
                status = "UNKNOWN"
        else:
            status = "OK"
        self.observe(method, status, duration)

    def _wrap_unary_unary(self, behaviour: Callable[..., Any], method: str) -> Callable[..., Any]:
        def guarded(request: Any, context: Any) -> Any:
            started = time.perf_counter()
            self.track_inflight(1)
            try:
                result = behaviour(request, context)
            except Exception:
                self._finish(method, started, context, failed=True)
                raise
            finally:
                self.track_inflight(-1)
            self._finish(method, started, context, failed=False)
            return result

        return guarded

    def _wrap_unary_stream(self, behaviour: Callable[..., Iterator[Any]], method: str) -> Callable[..., Iterator[Any]]:
        def guarded(request: Any, context: Any) -> Iterator[Any]:
            started = time.perf_counter()
            self.track_inflight(1)
            try:
                yield from behaviour(request, context)
            except Exception:
                self._finish(method, started, context, failed=True)
                raise
            else:
                self._finish(method, started, context, failed=False)
            finally:
                self.track_inflight(-1)

        return guarded

    def _wrap_stream_unary(self, behaviour: Callable[..., Any], method: str) -> Callable[..., Any]:
        def guarded(requests: Any, context: Any) -> Any:
            started = time.perf_counter()
            self.track_inflight(1)
            try:
                result = behaviour(requests, context)
            except Exception:
                self._finish(method, started, context, failed=True)
                raise
            finally:
                self.track_inflight(-1)
            self._finish(method, started, context, failed=False)
            return result

        return guarded

    def _wrap_stream_stream(
        self, behaviour: Callable[..., Iterator[Any]], method: str
    ) -> Callable[..., Iterator[Any]]:
        def guarded(requests: Any, context: Any) -> Iterator[Any]:
            started = time.perf_counter()
            self.track_inflight(1)
            try:
                yield from behaviour(requests, context)
            except Exception:
                self._finish(method, started, context, failed=True)
                raise
            else:
                self._finish(method, started, context, failed=False)
            finally:
                self.track_inflight(-1)

        return guarded


class _MetricsInterceptor(grpc.ServerInterceptor):
    """Wraps every handler so each RPC is counted once, whatever its streaming shape."""

    def __init__(self, metrics: GrpcMetrics) -> None:
        self.metrics = metrics

    def intercept_service(self, continuation: Callable[[Any], Any], handler_call_details: Any) -> Any:
        handler = continuation(handler_call_details)
        if handler is None:
            return handler
        method = getattr(handler_call_details, "method", None) or "unknown"
        if method.startswith(EXCLUDED_METHOD_PREFIXES):
            return handler
        metrics = self.metrics
        if handler.unary_unary is not None:
            return grpc.unary_unary_rpc_method_handler(
                metrics._wrap_unary_unary(handler.unary_unary, method),
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            )
        if handler.unary_stream is not None:
            return grpc.unary_stream_rpc_method_handler(
                metrics._wrap_unary_stream(handler.unary_stream, method),
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            )
        if handler.stream_unary is not None:
            return grpc.stream_unary_rpc_method_handler(
                metrics._wrap_stream_unary(handler.stream_unary, method),
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            )
        if handler.stream_stream is not None:
            return grpc.stream_stream_rpc_method_handler(
                metrics._wrap_stream_stream(handler.stream_stream, method),
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            )
        return handler


class _MetricsHandler(BaseHTTPRequestHandler):
    metrics: GrpcMetrics

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's contract
        if self.path.split("?")[0] != "/metrics":
            self.send_error(404)
            return
        payload = self.metrics.render().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        """Silent: a scrape every 15s must not fill the container log."""


def install_grpc_metrics(
    service: str,
    port: int | None = None,
    host: str = "0.0.0.0",
) -> GrpcMetrics:
    """Create the registry and start its HTTP listener.

    `port=0` (or `METRICS_PORT=0`) returns a registry with no listener, which is what the
    unit tests use; a port already taken is a startup error rather than a silent no-op,
    because a service that cannot be scraped should not look healthy.
    """
    metrics = GrpcMetrics(service)
    resolved = port if port is not None else int(os.getenv("METRICS_PORT", str(DEFAULT_METRICS_PORT)))
    if resolved == 0:
        return metrics

    handler_class = type("_BoundMetricsHandler", (_MetricsHandler,), {"metrics": metrics})
    server = ThreadingHTTPServer((host, resolved), handler_class)
    thread = threading.Thread(target=server.serve_forever, name=f"{service}-metrics", daemon=True)
    thread.start()
    return metrics
