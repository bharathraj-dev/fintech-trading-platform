"use client";

import { useEffect, useMemo, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { PriceVolumeChart, type SeriesPoint } from "../../components/charts/PriceVolumeChart";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { Instrument } from "../../lib/types";

type Candle = {
  open_time: string;
  open?: string | number;
  high?: string | number;
  low?: string | number;
  close: string | number;
  volume?: string | number;
};

const DAY = 86_400_000;

/**
 * Standard terminal look-back filters. `days` is the window length for the daily
 * archive; the two shortest windows read the 5-minute series instead, because one
 * daily bar cannot draw a line.
 */
const RANGES = [
  { id: "1D", days: 1 },
  { id: "1W", days: 7 },
  { id: "1M", days: 30 },
  { id: "3M", days: 91 },
  { id: "6M", days: 182 },
  { id: "1Y", days: 365 },
  { id: "3Y", days: 1095 },
  { id: "5Y", days: 1826 },
  { id: "10Y", days: 3652 },
  { id: "ALL", days: Number.POSITIVE_INFINITY },
] as const;

type RangeId = (typeof RANGES)[number]["id"];

const number = (value: unknown) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
};

function price(value: number) {
  if (!Number.isFinite(value)) return "—";
  if (value >= 1000) return value.toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 2 });
  if (value >= 1) return value.toFixed(2);
  return value.toFixed(4);
}

/**
 * Indian-market compact notation (40.12Cr), which is what the reference layout uses
 * and what most of the platform's target audience reads as "size".
 */
function compactVolume(value: number) {
  if (!Number.isFinite(value) || value <= 0) return "—";
  if (value >= 1e7) return `${(value / 1e7).toFixed(2)}Cr`;
  if (value >= 1e5) return `${(value / 1e5).toFixed(2)}L`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(2)}K`;
  return value.toFixed(0);
}

const pct = (value: number) => `${value >= 0 ? "+" : ""}${(value * 100).toFixed(1)}%`;

/** "0.0 years" for a one-day window reads as a bug; spell out the short units. */
function duration(years: number) {
  const plural = (value: number, unit: string) => `${value} ${unit}${value === 1 ? "" : "s"}`;
  if (years < 1 / 365.25) return plural(Math.max(Math.round(years * 365.25 * 24), 1), "hour");
  if (years < 1) return plural(Math.max(Math.round(years * 365.25), 1), "day");
  return `${years.toFixed(1)} years`;
}

function summarise(points: SeriesPoint[]) {
  if (points.length < 2) return null;
  const first = points[0].close;
  const last = points[points.length - 1].close;
  const years = Math.max((points[points.length - 1].t - points[0].t) / (365.25 * DAY), 1 / 365);

  let peak = first;
  let maxDrawdown = 0;
  for (const point of points) {
    peak = Math.max(peak, point.close);
    maxDrawdown = Math.min(maxDrawdown, point.close / peak - 1);
  }

  return {
    first,
    last,
    totalReturn: last / first - 1,
    // Annualising a few days of price action produces numbers like +4356% and reads as
    // nonsense, so a compound rate is only reported once there is a month to compound.
    cagr: years >= 30 / 365.25 ? Math.pow(last / first, 1 / years) - 1 : null,
    maxDrawdown,
    high: Math.max(...points.map((point) => point.close)),
    low: Math.min(...points.map((point) => point.close)),
    years,
  };
}

function mean(values: number[]) {
  return values.length === 0 ? 0 : values.reduce((total, value) => total + value, 0) / values.length;
}

export default function HistoryPage() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [selected, setSelected] = useState<Instrument | null>(null);
  const [daily, setDaily] = useState<Candle[]>([]);
  const [intraday, setIntraday] = useState<Candle[]>([]);
  const [range, setRange] = useState<RangeId>("10Y");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    async function load() {
      const list = await api.getInstruments().catch(() => [] as Instrument[]);
      setInstruments(list);
      if (list.length > 0) setSelected(list[0]);
      setLoading(false);
    }
    load();
  }, []);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    setRefreshing(true);
    Promise.all([
      api.getDailyHistory(selected.instrument_id, 4000).catch(() => []),
      // 5-minute bars over the last five sessions: the 1D and 1W filters read these.
      api.getCandles(selected.instrument_id, "5m", 2000).catch(() => []),
    ])
      .then(([dailyRows, intradayRows]) => {
        if (cancelled) return;
        setDaily(dailyRows as Candle[]);
        setIntraday(intradayRows as Candle[]);
      })
      .finally(() => {
        if (!cancelled) setRefreshing(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const window_ = RANGES.find((entry) => entry.id === range) ?? RANGES[RANGES.length - 1];

  /** Intraday series for 1D/1W; null when the archive has too few bars to be useful. */
  const intradaySeries = useMemo(() => {
    if (range !== "1D" && range !== "1W") return null;
    const points = intraday
      .map((candle) => ({
        t: new Date(candle.open_time).getTime(),
        close: number(candle.close),
        volume: number(candle.volume),
      }))
      .filter((point) => Number.isFinite(point.t) && point.close > 0)
      .sort((a, b) => a.t - b.t);
    if (points.length < 2) return null;
    // Anchor the window on the newest bar, not on the wall clock: a closed market
    // would otherwise produce an empty chart every evening.
    const cutoff = points[points.length - 1].t - window_.days * DAY;
    const visible = points.filter((point) => point.t >= cutoff);
    return visible.length >= 2 ? visible : null;
  }, [intraday, range, window_]);

  const dailySeries = useMemo(() => {
    const points = daily
      .map((candle) => ({
        t: new Date(candle.open_time).getTime(),
        close: number(candle.close),
        volume: number(candle.volume),
      }))
      .filter((point) => Number.isFinite(point.t) && point.close > 0)
      .sort((a, b) => a.t - b.t);
    if (points.length === 0) return [];
    if (!Number.isFinite(window_.days)) return points;
    const cutoff = points[points.length - 1].t - window_.days * DAY;
    const visible = points.filter((point) => point.t >= cutoff);
    return visible.length >= 2 ? visible : points.slice(-2);
  }, [daily, window_]);

  const usingIntraday = intradaySeries !== null;
  const points = intradaySeries ?? dailySeries;
  const summary = useMemo(() => summarise(points), [points]);

  /**
   * The most recently completed session, read from the daily archive. The seeder rolls
   * the newest intraday session up into a daily bar, so this is fresher than the
   * provider's own daily series — and unlike the live 5-minute rows it has a full day of
   * volume behind it, which is what makes the "versus average" comparison meaningful.
   */
  const session = useMemo(() => {
    if (daily.length === 0) return null;
    const latest = daily[daily.length - 1];
    const volumes = daily.slice(-90).map((candle) => number(candle.volume));
    return {
      open: number(latest.open ?? latest.close),
      high: number(latest.high ?? latest.close),
      low: number(latest.low ?? latest.close),
      close: number(latest.close),
      volume: number(latest.volume),
      avg30: mean(volumes.slice(-30)),
      avg90: mean(volumes),
      date: new Date(latest.open_time).toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        year: "numeric",
      }),
    };
  }, [daily]);

  /** 52-week range and distance from the high, both read from the daily archive. */
  const year = useMemo(() => {
    if (daily.length === 0) return null;
    const latest = new Date(daily[daily.length - 1].open_time).getTime();
    const cutoff = latest - 365 * DAY;
    const window52 = daily.filter((candle) => new Date(candle.open_time).getTime() >= cutoff);
    const rows = window52.length > 1 ? window52 : daily;
    const highs = rows.map((candle) => number(candle.high ?? candle.close));
    const lows = rows.map((candle) => number(candle.low ?? candle.close));
    const high = Math.max(...highs);
    const low = Math.min(...lows);
    const last = number(daily[daily.length - 1].close);
    return { high, low, last, fromHigh: last / high - 1, bars: rows.length };
  }, [daily]);

  const live = selected ? number(selected.last_price) : 0;
  // `price_change_24h` arrives as a percentage (0.35 means +0.35%), so the cash delta
  // is backed out of it rather than formatted from it directly.
  const dayChange = selected ? number(selected.price_change_24h) : 0;
  const dayDelta = live > 0 && dayChange > -100 ? live - live / (1 + dayChange / 100) : 0;

  const timeLabel = (t: number) => {
    const date = new Date(t);
    if (range === "1D") {
      return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    }
    if (range === "1W") {
      return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    }
    if (Number.isFinite(window_.days) && window_.days <= 365) {
      return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    }
    return date.toLocaleDateString(undefined, { month: "short", year: "numeric" });
  };

  const dash = (reason: string) => (
    <span className="stat-dash" title={reason}>
      —
    </span>
  );

  return (
    <AppShell>
      <header className="topbar">
        <div>
          <div className="eyebrow">Market terminal</div>
          <h1>Price history &amp; analytics</h1>
          <p className="muted">
            Years of real daily bars in PostgreSQL, plus five sessions of 5-minute bars. Volume is part of the
            archive, so every move can be checked against the liquidity behind it.
          </p>
        </div>
      </header>

      {loading ? (
        <Loading />
      ) : (
        <>
          <div className="chip-row" style={{ marginBottom: 14 }}>
            {instruments.map((instrument) => (
              <button
                key={instrument.instrument_id}
                className={`chip ${selected?.instrument_id === instrument.instrument_id ? "active" : ""}`}
                onClick={() => setSelected(instrument)}
                type="button"
              >
                {instrument.symbol}
              </button>
            ))}
          </div>

          <Card className="terminal">
            {/* Quote strip: what the asset is worth right now, before any chart. */}
            <div className="quote-strip">
              <div>
                <div className="quote-symbol">
                  {selected?.symbol}
                  <span className="badge">simulated feed</span>
                </div>
                <div className="quote-price">{price(live || (session?.close ?? 0))}</div>
                <div className={`quote-change ${dayChange >= 0 ? "success" : "error"}`}>
                  {dayChange >= 0 ? "▲" : "▼"} {price(Math.abs(dayDelta))} ({dayChange >= 0 ? "+" : "−"}
                  {Math.abs(dayChange).toFixed(2)}%) · 24h
                </div>
              </div>
              <div className="spacer" />
              <div className="quote-meta muted">
                <span>{usingIntraday ? "5-minute" : "daily"}</span>
                <span>{points.length.toLocaleString()} bars</span>
                <span>{session?.date ? `session ${session.date}` : "archive only"}</span>
                {refreshing && <span>loading…</span>}
              </div>
            </div>

            {/* Zone 1 — time filters. */}
            <div className="range-row">
              {RANGES.map((entry) => (
                <button
                  key={entry.id}
                  className={`chip ${range === entry.id ? "active" : ""}`}
                  onClick={() => setRange(entry.id)}
                  type="button"
                >
                  {entry.id}
                </button>
              ))}
            </div>

            {/* Zones 2 and 3 — price line over the volume histogram. */}
            <PriceVolumeChart
              points={points}
              label={`${selected?.symbol ?? "Instrument"} price over ${range}`}
              timeLabel={timeLabel}
              formatVolume={compactVolume}
            />

            {range === "1D" && !usingIntraday && (
              <p className="muted chart-note">
                The 5-minute archive is still empty for this instrument, so this window falls back to daily bars.
                Run <code>make seed-history-real</code> on a machine with internet to load five sessions.
              </p>
            )}
            <p className="muted chart-note">
              {summary
                ? `${range} window · archive ${new Date(points[0].t).toISOString().slice(0, 10)} → ${new Date(
                    points[points.length - 1].t
                  )
                    .toISOString()
                    .slice(0, 10)} · last archived close ${price(points[points.length - 1].close)}`
                : "No bars in this window."}
            </p>
          </Card>

          {/* Zone 4 — the analytics grid: session, valuation, long-term anchors. */}
          <div style={{ marginTop: 16 }}>
            <Card title="Ticker analytics">
              <div className="analytics-grid">
                <div className="analytics-col">
                  <h4>Session</h4>
                  <div className="stat-row">
                    <span className="muted">Open</span>
                    <span className="stat-value">{session ? price(session.open) : "—"}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">High</span>
                    <span className="stat-value">{session ? price(session.high) : "—"}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">Low</span>
                    <span className="stat-value">{session ? price(session.low) : "—"}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">Vol</span>
                    <span className="stat-value">
                      {compactVolume(session?.volume ?? 0)}
                      {session && session.avg30 > 0 && (
                        <em className="stat-aside">{(session.volume / session.avg30).toFixed(1)}× avg</em>
                      )}
                    </span>
                  </div>
                </div>

                <div className="analytics-col">
                  <h4>Valuation</h4>
                  <div className="stat-row">
                    <span className="muted">Mkt Cap</span>
                    {dash("The index itself is not a company, and this sandbox has no fundamentals feed.")}
                  </div>
                  <div className="stat-row">
                    <span className="muted">P/E</span>
                    {dash("Price ÷ earnings needs reported earnings; no fundamentals source is wired in.")}
                  </div>
                  <div className="stat-row">
                    <span className="muted">EPS</span>
                    {dash("Earnings per share comes from company filings, not a price feed.")}
                  </div>
                  <div className="stat-row">
                    <span className="muted">Beta</span>
                    {dash("Beta is measured against a benchmark index, which this platform does not carry.")}
                  </div>
                  <div className="stat-row">
                    <span className="muted">Yield</span>
                    {dash("Dividend yield needs declared dividends, which the archive does not include.")}
                  </div>
                </div>

                <div className="analytics-col">
                  <h4>52-week &amp; liquidity</h4>
                  <div className="stat-row">
                    <span className="muted">52W high</span>
                    <span className="stat-value">{year ? price(year.high) : "—"}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">52W low</span>
                    <span className="stat-value">{year ? price(year.low) : "—"}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">From 52W high</span>
                    <span className={`stat-value ${year && year.fromHigh < 0 ? "error" : "success"}`}>
                      {year ? pct(year.fromHigh) : "—"}
                    </span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">Avg vol 30D</span>
                    <span className="stat-value">{compactVolume(session?.avg30 ?? 0)}</span>
                  </div>
                  <div className="stat-row">
                    <span className="muted">Avg vol 90D</span>
                    <span className="stat-value">{compactVolume(session?.avg90 ?? 0)}</span>
                  </div>
                </div>
              </div>

              <p className="muted analytics-note">
                Blank valuation rows are not a loading bug. An index is not a single company, so market cap, P/E,
                EPS, beta and yield have no meaning for it — and this sandbox trades a simulated order book rather
                than carrying a corporate-fundamentals feed.
              </p>
            </Card>
          </div>

          {summary && (
            <div className="grid grid-4" style={{ marginTop: 16 }}>
              <Card className="metric" eyebrow={`Return · ${range}`}>
                <strong className={summary.totalReturn >= 0 ? "success" : "error"}>{pct(summary.totalReturn)}</strong>
              </Card>
              <Card className="metric" eyebrow="CAGR">
                <strong className={summary.cagr === null ? "muted" : summary.cagr >= 0 ? "success" : "error"}>
                  {summary.cagr === null ? "—" : pct(summary.cagr)}
                </strong>
              </Card>
              <Card className="metric" eyebrow="Max drawdown">
                <strong className="error">{pct(summary.maxDrawdown)}</strong>
              </Card>
              <Card className="metric" eyebrow="Range high">
                <strong>{price(summary.high)}</strong>
              </Card>
            </div>
          )}

          {summary && (
            <Card title="What this window shows">
              <ul className="lesson-list">
                <li>
                  <strong>{price(summary.first)}</strong> at the start of the window,{" "}
                  <strong>{price(summary.last)}</strong> at the end.
                </li>
                <li>
                  {summary.cagr === null
                    ? `${pct(summary.totalReturn)} over ${duration(summary.years)} — too short a window to annualise, so there is no compound rate to quote.`
                    : `${pct(summary.totalReturn)} in total over ${duration(
                        summary.years
                      )} is ${pct(summary.cagr)} per year compounded — the number that matters, not the headline.`}
                </li>
                <li>
                  The worst peak-to-trough fall in this window was {pct(summary.maxDrawdown)}. That is the loss you
                  would have had to sit through to earn the return above.
                </li>
                <li className="muted">
                  Close range: {price(summary.low)} – {price(summary.high)}. Buy-and-hold means living through that
                  drawdown.
                </li>
              </ul>
            </Card>
          )}
        </>
      )}
    </AppShell>
  );
}
