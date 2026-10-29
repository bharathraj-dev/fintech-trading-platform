"""Tests for the hand-rolled Prometheus exporter in ``common.metrics``."""

import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from common.metrics import install_metrics


def _client() -> tuple[TestClient, FastAPI]:
    app = FastAPI()

    @app.get("/items/{item_id}")
    def read_item(item_id: str) -> dict[str, str]:
        return {"item_id": item_id}

    @app.get("/boom")
    def boom() -> dict[str, str]:
        raise RuntimeError("kaboom")

    install_metrics(app, "test-service")
    return TestClient(app, raise_server_exceptions=False), app


def _samples(text: str, metric: str) -> dict[str, float]:
    # Label values may themselves contain braces (route templates such as
    # ``/items/{item_id}``), so the label group is greedy up to the trailing value.
    pattern = re.compile(rf"^{metric}\{{(.*)\}} ([\d.e+-]+)$", re.MULTILINE)
    return {match.group(1): float(match.group(2)) for match in pattern.finditer(text)}


def test_metrics_endpoint_reports_service_identity():
    client, _ = _client()
    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert 'service_up{service="test-service"} 1' in response.text
    assert "service_uptime_seconds{" in response.text


def test_requests_are_counted_by_route_template_not_raw_path():
    """Path parameters must not create one label set per identifier."""
    client, _ = _client()
    client.get("/items/aaa")
    client.get("/items/bbb")

    samples = _samples(client.get("/metrics").text, "http_requests_total")
    matching = {
        labels: value for labels, value in samples.items() if 'path="/items/{item_id}"' in labels
    }

    assert len(matching) == 1
    (labels, count), = matching.items()
    assert 'status="2xx"' in labels
    assert count == 2.0
    assert not any("/items/aaa" in labels for labels in samples)


def test_metrics_endpoint_does_not_count_itself():
    client, _ = _client()
    client.get("/metrics")

    samples = _samples(client.get("/metrics").text, "http_requests_total")
    assert not any('path="/metrics"' in labels for labels in samples)


def test_histogram_buckets_are_cumulative_and_terminate_at_infinity():
    client, _ = _client()
    client.get("/items/one")

    text = client.get("/metrics").text
    buckets = _samples(text, "http_request_duration_seconds_bucket")
    series = {labels: value for labels, value in buckets.items() if 'path="/items/{item_id}"' in labels}

    assert series, "expected histogram buckets for the exercised route"
    by_bound = {
        float(labels.rsplit('le="', 1)[1].rstrip('"')): value
        for labels, value in series.items()
        if 'le="+Inf"' not in labels
    }
    ordered = [by_bound[bound] for bound in sorted(by_bound)]
    assert ordered == sorted(ordered), "cumulative buckets must increase with the bound"
    assert ordered[-1] == series[next(labels for labels in series if 'le="+Inf"' in labels)]

    count = _samples(text, "http_request_duration_seconds_count")
    assert count[next(labels for labels in count if 'path="/items/{item_id}"' in labels)] == 1.0


def test_unhandled_errors_are_recorded_as_5xx():
    client, _ = _client()
    client.get("/boom")

    samples = _samples(client.get("/metrics").text, "http_requests_total")
    error_series = {labels: value for labels, value in samples.items() if 'status="5xx"' in labels}

    assert error_series, "a raised exception must be recorded as a 5xx sample"
    assert sum(error_series.values()) == 1.0


def test_inflight_gauge_returns_to_zero():
    client, _ = _client()
    client.get("/items/one")

    samples = _samples(client.get("/metrics").text, "http_requests_in_flight")
    assert list(samples.values()) == [0.0]
