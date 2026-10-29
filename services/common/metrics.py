"""Per-process Prometheus metrics without a third-party client dependency.

Each service is deployed as its own container with a single worker pool, so a
process-local registry is enough: Prometheus scrapes every replica and sums the
counters. Route templates (not raw URLs) are used as labels so path parameters
such as UUIDs cannot explode label cardinality.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from fastapi import FastAPI, Request, Response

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

EXCLUDED_PATHS: frozenset[str] = frozenset({"/metrics"})


class MetricsRegistry:
    """Thread-safe counters for one service process."""

    def __init__(self, service: str) -> None:
        self.service = service
        self.started_at = time.monotonic()
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_count: dict[tuple[str, str], int] = defaultdict(int)
        self._latency_buckets: dict[tuple[str, str], list[int]] = defaultdict(
            lambda: [0] * len(LATENCY_BUCKETS)
        )
        self._inflight = 0

    def observe(self, method: str, path: str, status_code: int, duration: float) -> None:
        key = (method, path, _status_class(status_code))
        latency_key = (method, path)
        bucket_index = _bucket_index(duration)
        with self._lock:
            self._requests[key] += 1
            self._latency_sum[latency_key] += duration
            self._latency_count[latency_key] += 1
            bucket = self._latency_buckets[latency_key]
            # Prometheus cumulative buckets: every bucket above the sample counts.
            for index in range(bucket_index, len(LATENCY_BUCKETS)):
                bucket[index] += 1

    def track_inflight(self, delta: int) -> None:
        with self._lock:
            self._inflight += delta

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
            "# HELP http_requests_in_flight Requests currently being handled.",
            "# TYPE http_requests_in_flight gauge",
            f'http_requests_in_flight{{service="{service}"}} {inflight}',
            "# HELP http_requests_total Completed HTTP requests by route and status class.",
            "# TYPE http_requests_total counter",
        ]
        for (method, path, status_class), count in sorted(requests.items()):
            lines.append(
                f'http_requests_total{{service="{service}",method="{method}",'
                f'path="{path}",status="{status_class}"}} {count}'
            )

        lines.extend(
            [
                "# HELP http_request_duration_seconds HTTP request latency by route.",
                "# TYPE http_request_duration_seconds histogram",
            ]
        )
        for (method, path), bucket in sorted(latency_buckets.items()):
            labels = f'service="{service}",method="{method}",path="{path}"'
            for index, bound in enumerate(LATENCY_BUCKETS):
                lines.append(
                    f'http_request_duration_seconds_bucket{{{labels},le="{bound}"}} {bucket[index]}'
                )
            lines.append(f'http_request_duration_seconds_bucket{{{labels},le="+Inf"}} '
                         f'{latency_count.get((method, path), 0)}')
            lines.append(
                f'http_request_duration_seconds_sum{{{labels}}} {latency_sum.get((method, path), 0.0):.6f}'
            )
            lines.append(
                f'http_request_duration_seconds_count{{{labels}}} {latency_count.get((method, path), 0)}'
            )
        return "\n".join(lines) + "\n"


def _status_class(status_code: int) -> str:
    return f"{status_code // 100}xx"


def _bucket_index(duration: float) -> int:
    for index, bound in enumerate(LATENCY_BUCKETS):
        if duration <= bound:
            return index
    return len(LATENCY_BUCKETS) - 1


def _route_template(request: Request) -> str:
    """Return the matched route pattern so labels stay bounded."""
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if template:
        return template
    return "unmatched"


def install_metrics(app: FastAPI, service: str) -> MetricsRegistry:
    """Attach a request-counter middleware and a ``/metrics`` endpoint."""
    registry = MetricsRegistry(service)

    @app.middleware("http")
    async def _metrics_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.url.path in EXCLUDED_PATHS:
            return await call_next(request)
        started = time.perf_counter()
        registry.track_inflight(1)
        try:
            response = await call_next(request)
        except Exception:
            registry.track_inflight(-1)
            registry.observe(request.method, _route_template(request), 500, time.perf_counter() - started)
            raise
        registry.track_inflight(-1)
        registry.observe(
            request.method,
            _route_template(request),
            response.status_code,
            time.perf_counter() - started,
        )
        return response

    @app.get("/metrics", include_in_schema=False)
    def _metrics() -> Response:
        return Response(content=registry.render(), media_type="text/plain; version=0.0.4")

    app.state.metrics_registry = registry
    return registry
