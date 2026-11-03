"""Concurrent load against the running edge.

This is a measurement, not a test: it says nothing about correctness and is deliberately
not part of `make verify`. What it answers is the question the test suite cannot — how many
requests per second the edge and the services behind it sustain, and where the latency tail
sits before it becomes a support ticket.

Two things to know before reading the numbers:

* Nginx and Kong enforce rate limits. A 429 is the system working as designed, so it is
  counted separately from a 5xx and does not fail the run unless you ask it to.
* The market endpoints are the cheapest real routes on the platform (one indexed read
  each), so this measures the proxy and the connection pool rather than the money path.
  Point `--path` at an order submission if you want the expensive number.

Usage (the edge is the only published port):

    make load-test
    make load-test CLIENTS=50 SECONDS=60 TOKEN=<access_token>
    python3 scripts/load_test.py --path /api/orders?limit=50 --token "$TOKEN"
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import httpx


class Results:
    """Latency and status samples, safe to write from every worker thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.latencies: list[float] = []
        self.statuses: Counter[int] = Counter()
        self.by_path: dict[str, list[float]] = {}
        self.failures = 0

    def record(self, path: str, status: int, elapsed: float) -> None:
        with self._lock:
            self.latencies.append(elapsed)
            self.statuses[status] += 1
            self.by_path.setdefault(path, []).append(elapsed)
            if not 200 <= status < 300 and status != 429:
                self.failures += 1

    def record_error(self, path: str, elapsed: float) -> None:
        with self._lock:
            self.latencies.append(elapsed)
            self.statuses[0] += 1
            self.by_path.setdefault(path, []).append(elapsed)
            self.failures += 1


def _percentile(samples: list[float], fraction: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index] * 1000.0


def _discover(client: httpx.Client, base_url: str) -> str | None:
    """The first instrument id, so the snapshot route can be exercised for real."""
    try:
        response = client.get(f"{base_url}/api/market/instruments", timeout=10.0)
        response.raise_for_status()
        instruments = response.json()
    except Exception as error:  # noqa: BLE001 - a failed discovery is the diagnostic
        print(f"could not read the instrument catalogue: {error}", file=sys.stderr)
        return None
    if not isinstance(instruments, list) or not instruments:
        print("the instrument catalogue is empty; seed the market data first", file=sys.stderr)
        return None
    # The market service names this field `instrument_id`; the chart endpoints use the
    # same id under a path parameter, which is what the snapshot route expects.
    instrument_id = instruments[0].get("instrument_id")
    if not instrument_id:
        print(f"unexpected catalogue entry: {instruments[0]!r}", file=sys.stderr)
        return None
    return str(instrument_id)


def _worker(
    base_url: str,
    path: str,
    headers: dict[str, str],
    deadline: float,
    results: Results,
    verify: bool | str,
) -> None:
    with httpx.Client(base_url=base_url, headers=headers, timeout=10.0, verify=verify) as client:
        while time.monotonic() < deadline:
            started = time.perf_counter()
            try:
                response = client.get(path)
            except Exception:  # noqa: BLE001 - transport failures are load-test data
                results.record_error(path, time.perf_counter() - started)
                continue
            results.record(path, response.status_code, time.perf_counter() - started)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Concurrent load against the Northstar edge.")
    parser.add_argument("--base-url", default="https://localhost:8443")
    parser.add_argument(
        "--ca-bundle",
        default=None,
        help="CA certificate for the edge (defaults to the local development CA)",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="skip certificate verification; the edge only presents the local development CA",
    )
    parser.add_argument("--path", default="", help="defaults to the snapshot route of the first instrument")
    parser.add_argument("--token", default="", help="bearer token for authenticated routes")
    parser.add_argument("--clients", type=int, default=20, help="concurrent workers")
    parser.add_argument("--seconds", type=float, default=30.0, help="how long to push")
    parser.add_argument("--max-error-rate", type=float, default=0.01, help="fail above this share of 5xx/transport errors")
    args = parser.parse_args(argv)

    # The edge stopped serving plaintext: :8080 redirects to the TLS listener, and the
    # certificate is signed by a CA the system trust store has never heard of. Default to
    # that CA, which lives on the host, instead of failing every worker with a transport
    # error that looks like an outage.
    if args.insecure:
        verify: bool | str = False
    else:
        candidate = args.ca_bundle or str(Path(__file__).resolve().parent.parent / "gateway" / "tls" / "certs" / "ca.crt")
        if not Path(candidate).is_file():
            print(
                f"no CA bundle at {candidate}; run `make up` to issue one, pass --ca-bundle, or use --insecure",
                file=sys.stderr,
            )
            return 2
        verify = candidate

    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    path = args.path
    if not path:
        with httpx.Client(headers=headers, verify=verify) as client:
            instrument_id = _discover(client, args.base_url)
        if instrument_id is None:
            return 2
        path = f"/api/market/snapshot/{instrument_id}"

    results = Results()
    deadline = time.monotonic() + args.seconds
    workers = [
        threading.Thread(
            target=_worker,
            args=(args.base_url, path, headers, deadline, results, verify),
            name=f"load-{index}",
            daemon=True,
        )
        for index in range(max(1, args.clients))
    ]
    started = time.monotonic()
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    elapsed = time.monotonic() - started

    total = len(results.latencies)
    if total == 0:
        print("no requests completed; is the stack up?", file=sys.stderr)
        return 2
    error_rate = results.failures / total

    print(f"target     {args.base_url}{path}")
    print(f"workers    {args.clients} for {elapsed:.1f}s")
    print(f"requests   {total} ({total / elapsed:.1f} req/s)")
    print(f"errors     {results.failures} ({error_rate:.2%})")
    print(
        "latency    "
        f"p50 {_percentile(results.latencies, 0.50):.1f}ms  "
        f"p95 {_percentile(results.latencies, 0.95):.1f}ms  "
        f"p99 {_percentile(results.latencies, 0.99):.1f}ms  "
        f"max {max(results.latencies) * 1000.0:.1f}ms"
    )
    print("status     " + ", ".join(f"{status or 'transport'}={count}" for status, count in sorted(results.statuses.items())))
    for other_path, samples in sorted(results.by_path.items()):
        print(f"  {other_path}: n={len(samples)} p95={_percentile(samples, 0.95):.1f}ms")

    if error_rate > args.max_error_rate:
        print(
            f"error rate {error_rate:.2%} exceeds the {args.max_error_rate:.2%} ceiling",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
