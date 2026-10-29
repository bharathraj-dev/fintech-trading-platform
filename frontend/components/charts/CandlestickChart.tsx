"use client";

import { useMemo, useState } from "react";

export type Candle = {
    open_time: string;
    open?: string | number;
    high?: string | number;
    low?: string | number;
    close: string | number;
    volume?: string | number;
};

type Bar = { t: number; open: number; high: number; low: number; close: number; volume: number };

const WIDTH = 1000;
const VOLUME_HEIGHT = 60;
const PAD = 8;

/**
 * Normalise the API rows into numbers once, and tolerate a partial feed: a row that
 * arrives without a high or low is flattened to its open/close rather than dropped,
 * because dropping it would leave a hole in the series.
 */
function toBars(candles: Candle[]): Bar[] {
    return candles
        .map((candle) => {
            const close = Number(candle.close);
            const open = Number(candle.open ?? close);
            return {
                t: new Date(candle.open_time).getTime(),
                open,
                close,
                high: Number(candle.high ?? Math.max(open, close)),
                low: Number(candle.low ?? Math.min(open, close)),
                volume: Number(candle.volume ?? 0),
            };
        })
        .filter(
            (bar) =>
                Number.isFinite(bar.t) &&
                Number.isFinite(bar.open) &&
                Number.isFinite(bar.close) &&
                Number.isFinite(bar.high) &&
                Number.isFinite(bar.low)
        )
        .sort((a, b) => a.t - b.t);
}

function priceLabel(value: number, digits: number) {
    return value.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/**
 * OHLC candlesticks with a volume strip underneath.
 *
 * Each candle is one wick (high to low) and one body (open to close). The body is
 * filled green when the close finishes above the open and red when it finishes below;
 * when the two are all but equal the body collapses to a one-pixel line, which is
 * exactly the doji the shape is supposed to show — so the body is never allowed to
 * round away to nothing.
 *
 * The plot uses `preserveAspectRatio="none"`, so everything that must stay crisp
 * (axis text, wick strokes) lives outside the SVG or carries a non-scaling stroke.
 */
export function CandlestickChart({
    candles,
    height = 300,
    label = "Candlestick chart",
    timeLabel,
    formatVolume,
}: {
    candles: Candle[];
    height?: number;
    label?: string;
    timeLabel: (t: number) => string;
    formatVolume: (value: number) => string;
}) {
    const [hover, setHover] = useState<{ index: number; percent: number } | null>(null);

    const bars = useMemo(() => toBars(candles), [candles]);

    const shape = useMemo(() => {
        if (bars.length === 0) return null;
        // Scale on the wick extremes: the high and low are the prices the market
        // actually printed, so those are the axis bounds a trader expects.
        const high = Math.max(...bars.map((bar) => bar.high));
        const low = Math.min(...bars.map((bar) => bar.low));
        // A perfectly flat series would divide by zero; open it up by half a percent.
        const flat = high === low;
        const top = flat ? high + Math.max(high * 0.005, 0.01) : high;
        const bottom = flat ? low - Math.max(low * 0.005, 0.01) : low;
        const span = top - bottom;
        const plot = height - PAD * 2;
        const y = (value: number) => PAD + plot - ((value - bottom) / span) * plot;

        const slot = WIDTH / bars.length;
        // Leave a gap between candles so the series reads as separate sessions rather
        // than one continuous block, but keep a visible body even when a window is
        // carrying hundreds of candles across a half-width card.
        const bodyWidth = Math.min(Math.max(slot * 0.62, 1.2), 18);
        const maxVolume = Math.max(...bars.map((bar) => bar.volume), 1);

        return {
            top,
            bottom,
            y,
            digits: top >= 1 ? 2 : 4,
            columns: bars.map((bar, index) => {
                const center = slot * index + slot / 2;
                const openY = y(bar.open);
                const closeY = y(bar.close);
                return {
                    key: `${bar.t}-${index}`,
                    center,
                    bodyX: center - bodyWidth / 2,
                    bodyWidth,
                    bodyY: Math.min(openY, closeY),
                    bodyHeight: Math.max(Math.abs(closeY - openY), 1.2),
                    wick: { top: y(bar.high), bottom: y(bar.low) },
                    up: bar.close >= bar.open,
                    volumeX: slot * index,
                    volumeWidth: bodyWidth,
                    volumeHeight: Math.max((bar.volume / maxVolume) * VOLUME_HEIGHT, bar.volume > 0 ? 1.5 : 0),
                };
            }),
        };
    }, [bars, height]);

    if (!shape) {
        return (
            <div className="chart-empty" role="status">
                No candles in this interval yet — the one-minute series only starts once the live feed runs.
            </div>
        );
    }

    const last = bars[bars.length - 1];
    const active = hover ? bars[hover.index] : last;
    const activeUp = active.close >= active.open;
    // The tooltip is centred on the crosshair, so pin it away from the card edges or
    // it hangs half outside the plot on the first and last candle.
    const tipLeft = Math.min(Math.max(hover?.percent ?? 100, 14), 86);

    const levels = [1, 0.75, 0.5, 0.25, 0];
    // One tick per candle while the series is short: five evenly spaced ticks across two
    // bars all land on the same two times and read as a rendering fault.
    const tickCount = Math.min(5, bars.length);
    const ticks = Array.from({ length: tickCount }, (_, index) =>
        bars[Math.round((index * (bars.length - 1)) / Math.max(tickCount - 1, 1))]
    );

    return (
        <div className="tv-chart cdl-chart">
            <div className="tv-plot" style={{ height }}>
                <div className="tv-yaxis">
                    {levels.map((fraction) => (
                        <span key={fraction}>{priceLabel(shape.top - (shape.top - shape.bottom) * (1 - fraction), shape.digits)}</span>
                    ))}
                </div>
                <div
                    className="tv-canvas"
                    onMouseLeave={() => setHover(null)}
                    onMouseMove={(event) => {
                        const rect = event.currentTarget.getBoundingClientRect();
                        if (rect.width === 0) return;
                        const ratio = Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1);
                        setHover({ index: Math.round(ratio * (bars.length - 1)), percent: ratio * 100 });
                    }}
                >
                    <svg viewBox={`0 0 ${WIDTH} ${height}`} preserveAspectRatio="none" role="img" aria-label={label}>
                        {levels.map((fraction) => {
                            const gridY = PAD + (height - PAD * 2) * (1 - fraction);
                            return (
                                <line
                                    key={fraction}
                                    x1={0}
                                    x2={WIDTH}
                                    y1={gridY}
                                    y2={gridY}
                                    stroke="var(--line)"
                                    strokeWidth={1}
                                    strokeDasharray={fraction === 0 ? undefined : "4 6"}
                                    vectorEffect="non-scaling-stroke"
                                />
                            );
                        })}
                        {shape.columns.map((column) => {
                            const color = column.up ? "var(--green)" : "var(--red)";
                            return (
                                <g key={column.key}>
                                    <line
                                        x1={column.center}
                                        x2={column.center}
                                        y1={column.wick.top}
                                        y2={column.wick.bottom}
                                        stroke={color}
                                        strokeWidth={1}
                                        vectorEffect="non-scaling-stroke"
                                    />
                                    <rect
                                        x={column.bodyX}
                                        y={column.bodyY}
                                        width={column.bodyWidth}
                                        height={column.bodyHeight}
                                        fill={color}
                                        rx={0.5}
                                    />
                                </g>
                            );
                        })}
                        {hover && (
                            <line
                                x1={(hover.percent / 100) * WIDTH}
                                x2={(hover.percent / 100) * WIDTH}
                                y1={0}
                                y2={height}
                                stroke="var(--muted)"
                                strokeWidth={1}
                                strokeDasharray="4 4"
                                vectorEffect="non-scaling-stroke"
                            />
                        )}
                    </svg>
                    <div className={`tv-tooltip cdl-tooltip ${hover ? "visible" : "hidden"}`} style={{ left: `${tipLeft}%` }}>
                        <strong className={activeUp ? "cdl-up" : "cdl-down"}>{priceLabel(active.close, shape.digits)}</strong>
                        <span>{timeLabel(active.t)}</span>
                        <dl>
                            <div>
                                <dt>O</dt>
                                <dd>{priceLabel(active.open, shape.digits)}</dd>
                            </div>
                            <div>
                                <dt>H</dt>
                                <dd>{priceLabel(active.high, shape.digits)}</dd>
                            </div>
                            <div>
                                <dt>L</dt>
                                <dd>{priceLabel(active.low, shape.digits)}</dd>
                            </div>
                            <div>
                                <dt>C</dt>
                                <dd>{priceLabel(active.close, shape.digits)}</dd>
                            </div>
                        </dl>
                        <span>Vol {formatVolume(active.volume)}</span>
                    </div>
                </div>
            </div>

            <div className="tv-vol-row">
                <div className="tv-vol-axis">Vol</div>
                <svg className="tv-vol" viewBox={`0 0 ${WIDTH} ${VOLUME_HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
                    {shape.columns.map((column) => (
                        <rect
                            key={column.key}
                            x={column.volumeX}
                            y={VOLUME_HEIGHT - column.volumeHeight}
                            width={column.bodyWidth}
                            height={column.volumeHeight}
                            fill={column.up ? "var(--green)" : "var(--red)"}
                            opacity={0.22}
                        />
                    ))}
                </svg>
            </div>

            <div className="tv-xaxis">
                {ticks.map((bar, index) => (
                    <span key={`${bar.t}-${index}`}>{timeLabel(bar.t)}</span>
                ))}
            </div>

            <div className="cdl-key">
                <span>
                    <i className="cdl-swatch cdl-swatch-up" /> close above open
                </span>
                <span>
                    <i className="cdl-swatch cdl-swatch-down" /> close below open
                </span>
                <span className="muted">{bars.length.toLocaleString()} candles</span>
            </div>
        </div>
    );
}
