"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { CandlestickChart, type Candle } from "../../components/charts/CandlestickChart";
import { OrderBook } from "../../components/orderbook/OrderBook";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { api } from "../../lib/api";
import { createMarketSocket, type SocketState } from "../../lib/websocket";
import type { Instrument } from "../../lib/types";

/**
 * The four candle intervals the market service stores, with the number of bars that
 * reads well in the card and the bucket width a live tick is folded into.
 */
const INTERVALS = [
  { id: "1m", label: "1m", limit: 120, step: 60_000 },
  { id: "5m", label: "5m", limit: 160, step: 300_000 },
  { id: "1h", label: "1h", limit: 120, step: 3_600_000 },
  { id: "1d", label: "1D", limit: 120, step: 86_400_000 },
] as const;

type IntervalId = (typeof INTERVALS)[number]["id"];

/** Indian-market compact notation, matching the History page: 40.12Cr. */
function compactVolume(value: number) {
  if (!Number.isFinite(value) || value <= 0) return "—";
  if (value >= 1e7) return `${(value / 1e7).toFixed(2)}Cr`;
  if (value >= 1e5) return `${(value / 1e5).toFixed(2)}L`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(2)}K`;
  return value.toFixed(0);
}

/**
 * Fold a live tick into the newest candle.
 *
 * A tick inside the open bucket only moves the close, stretches the high/low, and adds
 * its traded size to the volume. The first tick past the bucket boundary opens a new
 * candle at that price — without this the chart would freeze at the last archived bar
 * and the live feed would be invisible.
 */
function foldTick(
  candles: Candle[],
  price: number,
  size: number,
  eventTime: string | undefined,
  step: number,
  keep: number
): Candle[] {
  const parsed = eventTime ? new Date(eventTime).getTime() : Date.now();
  const bucket = Math.floor((Number.isFinite(parsed) ? parsed : Date.now()) / step) * step;
  const last = candles[candles.length - 1];
  if (!last) {
    return [{ open_time: new Date(bucket).toISOString(), open: price, high: price, low: price, close: price, volume: size }];
  }
  const lastStart = new Date(last.open_time).getTime();
  if (!Number.isFinite(lastStart) || bucket > lastStart) {
    const fresh: Candle = {
      open_time: new Date(bucket).toISOString(),
      open: price,
      high: price,
      low: price,
      close: price,
      volume: size,
    };
    return [...candles, fresh].slice(-keep);
  }
  const updated: Candle = {
    ...last,
    high: Math.max(Number(last.high ?? last.close), price),
    low: Math.min(Number(last.low ?? last.close), price),
    close: price,
    volume: Number(last.volume ?? 0) + size,
  };
  return [...candles.slice(0, -1), updated];
}

export default function MarketsPage() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [selectedInstrument, setSelectedInstrument] = useState<Instrument | null>(null);
  const [candleInterval, setCandleInterval] = useState<IntervalId>("5m");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [candlesReady, setCandlesReady] = useState(false);
  const [bids, setBids] = useState<{ price: string; quantity: string; order_count?: number }[]>([]);
  const [asks, setAsks] = useState<{ price: string; quantity: string; order_count?: number }[]>([]);
  const [socketState, setSocketState] = useState<SocketState>("connecting");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const spec = useMemo(
    () => INTERVALS.find((entry) => entry.id === candleInterval) ?? INTERVALS[1],
    [candleInterval]
  );

  // The socket subscription outlives an interval switch, so the handler reads the
  // current bucket width through a ref instead of reconnecting on every chip click.
  const specRef = useRef(spec);
  useEffect(() => {
    specRef.current = spec;
  }, [spec]);

  const loadInstruments = useCallback(async () => {
    try {
      const insts = await api.getInstruments();
      setInstruments(insts);
      if (insts.length > 0) {
        // Functional update: reading selectedInstrument here would make the load depend
        // on it and refetch the instrument list on every selection.
        setSelectedInstrument((current) => current ?? insts[0]);
      }
      setLoadError(null);
    } catch {
      setLoadError("Could not load the instrument board.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadInstruments();
  }, [loadInstruments]);

  async function retryLoad() {
    setLoading(true);
    await loadInstruments();
  }

  useEffect(() => {
    if (!selectedInstrument) return;
    let cancelled = false;
    setCandlesReady(false);
    api
      .getCandles(selectedInstrument.instrument_id, spec.id, spec.limit)
      .then((rows) => {
        if (!cancelled) setCandles((rows as Candle[]) ?? []);
      })
      .catch(() => {
        if (!cancelled) setCandles([]);
      })
      .finally(() => {
        if (!cancelled) setCandlesReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedInstrument, spec]);

  useEffect(() => {
    if (!selectedInstrument) return;

    api.getMarketSnapshot(selectedInstrument.instrument_id).then((snap) => {
      if (snap) {
        if (snap.bids) {
          setBids(snap.bids.map((b): { price: string; quantity: string; order_count?: number } => Array.isArray(b)
            ? { price: String(b[0]), quantity: String(b[1]) }
            : { price: String(b.price), quantity: String(b.quantity), order_count: b.order_count }));
        }
        if (snap.asks) {
          setAsks(snap.asks.map((a): { price: string; quantity: string; order_count?: number } => Array.isArray(a)
            ? { price: String(a[0]), quantity: String(a[1]) }
            : { price: String(a.price), quantity: String(a.quantity), order_count: a.order_count }));
        }
      }
    }).catch(() => null);

    const cleanup = createMarketSocket(
      (msg) => {
        if (msg.instrument_id === selectedInstrument.instrument_id || !msg.instrument_id) {
          const price = Number(msg.last_price);
          const size = Math.abs(Number(msg.last_quantity) || 0);
          if (Number.isFinite(price) && price > 0) {
            const { step, limit } = specRef.current;
            const eventTime = typeof msg.event_time === "string" ? msg.event_time : undefined;
            setCandles((prev) => foldTick(prev, price, size, eventTime, step, limit));
          }
          if (msg.bids && Array.isArray(msg.bids)) {
            setBids(msg.bids.map((b): { price: string; quantity: string; order_count?: number } => Array.isArray(b)
              ? { price: String(b[0]), quantity: String(b[1]) }
              : { price: String(b.price), quantity: String(b.quantity), order_count: b.order_count }));
          }
          if (msg.asks && Array.isArray(msg.asks)) {
            setAsks(msg.asks.map((a): { price: string; quantity: string; order_count?: number } => Array.isArray(a)
              ? { price: String(a[0]), quantity: String(a[1]) }
              : { price: String(a.price), quantity: String(a.quantity), order_count: a.order_count }));
          }
        }
      },
      (state) => setSocketState(state),
      { instrumentIds: [selectedInstrument.instrument_id], depth: 10 }
    );

    return cleanup;
  }, [selectedInstrument]);

  // The date belongs on the label: a five-session 5m window repeats the same
  // clock times on every day it covers. 24-hour keeps five labels inside the card.
  const timeLabel = (t: number) => {
    const date = new Date(t);
    if (candleInterval === "1d") {
      return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    }
    return date.toLocaleString(undefined, {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  };

  const lastClose = candles.length > 0 ? Number(candles[candles.length - 1].close) : 0;

  return (
    <AppShell>
      <header className="topbar">
        <div>
          <div className="eyebrow">Live streaming market feeds</div>
          <h1>Markets</h1>
          <p className="muted">Real-time Level 2 depth, candlestick charts, and pricing.</p>
        </div>
        <StatusBadge value={socketState === "connected" ? "active" : socketState} />
      </header>

      {loading ? (
        <Loading />
      ) : loadError ? (
        <Card title="Markets unavailable" eyebrow="Could not load">
          <p className="error" role="alert">
            {loadError}
          </p>
          <p className="muted">The live feed is paused until the instrument list loads.</p>
          <div className="form-row">
            <Button className="secondary" onClick={retryLoad}>
              Try again
            </Button>
          </div>
        </Card>
      ) : (
        <>
          <Card title="Instrument board">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Symbol</th>
                    <th>Last</th>
                    <th>Bid</th>
                    <th>Ask</th>
                    <th>Spread</th>
                    <th>Change</th>
                    <th>Volume</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {instruments.map((inst) => (
                    <tr
                      key={inst.instrument_id}
                      style={{
                        cursor: "pointer",
                        background:
                          selectedInstrument?.instrument_id === inst.instrument_id
                            ? "var(--bg-card-hover, rgba(255,255,255,0.05))"
                            : "transparent",
                      }}
                      onClick={() => setSelectedInstrument(inst)}
                    >
                      <td>
                        <strong>{inst.symbol}</strong>
                      </td>
                      <td>{inst.last_price ?? "--"}</td>
                      <td>{inst.bid_price ?? "--"}</td>
                      <td>{inst.ask_price ?? "--"}</td>
                      <td>{inst.spread ?? "--"}</td>
                      <td>{inst.price_change_24h ?? "--"}</td>
                      <td>{inst.volume_24h ?? "--"}</td>
                      <td>
                        <StatusBadge value={inst.status ?? "active"} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          {/* Full width: a candle body needs a couple of pixels to stay legible, and a
              half-width card turns a five-session 5m series into a hairline hatch. */}
          <div style={{ marginTop: 16 }}>
            <Card title={`Candlesticks (${selectedInstrument?.symbol || "Select instrument"})`}>
              <div className="range-row" role="group" aria-label="Candle interval">
                {INTERVALS.map((entry) => (
                  <button
                    key={entry.id}
                    type="button"
                    className={`chip ${entry.id === candleInterval ? "active" : ""}`}
                    aria-pressed={entry.id === candleInterval}
                    onClick={() => setCandleInterval(entry.id)}
                  >
                    {entry.label}
                  </button>
                ))}
              </div>

              {!candlesReady ? (
                <Loading />
              ) : (
                <CandlestickChart
                  candles={candles}
                  height={280}
                  label={`${selectedInstrument?.symbol ?? "Instrument"} candlestick chart`}
                  timeLabel={timeLabel}
                  formatVolume={compactVolume}
                />
              )}

              <p className="muted chart-note">
                {candles.length > 0
                  ? `${spec.label} candles · last ${lastClose.toFixed(2)} · body = open→close, wick = high/low`
                  : `No ${spec.label} candles stored yet.`}
              </p>
            </Card>
          </div>

          <div style={{ marginTop: 16 }}>
            <Card title={`Order book (${selectedInstrument?.symbol || "Select instrument"})`}>
              <OrderBook bids={bids} asks={asks} />
            </Card>
          </div>
        </>
      )}
    </AppShell>
  );
}
