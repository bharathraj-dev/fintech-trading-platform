"use client";

import { useId, useMemo, useState } from "react";

export type SeriesPoint = { t: number; close: number; volume: number };

const WIDTH = 1000;
const VOLUME_HEIGHT = 72;

/**
 * Keep roughly one point per pixel column. A fifteen-year daily series is ~3,900
 * points; drawing all of them makes a path string several hundred kilobytes long for
 * no visible gain, and the browser chokes on the volume bars.
 */
function downsample(points: SeriesPoint[], target = 620): SeriesPoint[] {
    if (points.length <= target) return points;
    const stride = Math.ceil(points.length / target);
    const kept = points.filter((_, index) => index % stride === 0);
    const last = points[points.length - 1];
    if (kept[kept.length - 1] !== last) kept.push(last);
    return kept;
}

function priceLabel(value: number, digits: number) {
    return value.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/**
 * Price line with a volume histogram underneath — the layout every trading terminal
 * uses. Gridlines and the axis labels are the only chrome; the two zones share one x
 * scale so a volume bar always sits under the candle that produced it.
 *
 * The plot uses `preserveAspectRatio="none"`, so nothing that must not stretch (text,
 * strokes) lives inside the SVG: labels are HTML and every stroke carries
 * `vectorEffect="non-scaling-stroke"`.
 */
export function PriceVolumeChart({
    points,
    height = 300,
    label = "Price history",
    timeLabel,
    formatVolume,
}: {
    points: SeriesPoint[];
    height?: number;
    label?: string;
    timeLabel: (t: number) => string;
    formatVolume: (value: number) => string;
}) {
    const gradientId = useId();
    const [hover, setHover] = useState<{ index: number; percent: number } | null>(null);

    const series = useMemo(() => downsample(points.filter((p) => Number.isFinite(p.close))), [points]);

    const shape = useMemo(() => {
        if (series.length < 2) return null;
        // Bounds come from every point, not the downsampled path: sampling can drop the
        // exact peak, which would leave the y-axis top below the window's real high.
        const lows = points.filter((p) => Number.isFinite(p.close)).map((p) => p.close);
        const rawLow = Math.min(...lows);
        const rawHigh = Math.max(...lows);
        // Scale to the traded range exactly, like a terminal: padding the y-axis by a
        // percentage of the *range* puts labels under prices that never traded. A flat
        // series still needs a span, so open it up by half a percent.
        const flat = rawHigh === rawLow;
        const low = flat ? rawLow - Math.max(rawHigh * 0.005, 0.01) : rawLow;
        const high = flat ? rawHigh + Math.max(rawHigh * 0.005, 0.01) : rawHigh;
        const span = high - low;
        const plot = height - 16;

        const y = (value: number) => 8 + plot - ((value - low) / span) * plot;
        const x = (index: number) => (index / (series.length - 1)) * WIDTH;
        const path = series
            .map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(2)},${y(point.close).toFixed(2)}`)
            .join(" ");
        const area = `${path} L${WIDTH},${height} L0,${height} Z`;

        const maxVolume = Math.max(...series.map((p) => p.volume), 1);
        const barWidth = Math.max(WIDTH / series.length - (WIDTH / series.length) * 0.25, 1.2);
        const step = WIDTH / series.length;

        return {
            low,
            high,
            path,
            area,
            y,
            line: { x1: 0, x2: WIDTH, y1: y(series[series.length - 1].close), y2: y(series[series.length - 1].close) },
            volumes: series.map((point, index) => {
                const previous = index === 0 ? point.close : series[index - 1].close;
                return {
                    x: index * step,
                    width: barWidth,
                    height: Math.max((point.volume / maxVolume) * VOLUME_HEIGHT, point.volume > 0 ? 1.5 : 0),
                    up: point.close >= previous,
                };
            }),
            digits: rawHigh >= 1000 ? 2 : rawHigh >= 1 ? 2 : 4,
        };
    }, [series, points, height]);

    if (!shape) {
        return (
            <div className="chart-empty" role="status">
                No bars in this window yet — try a wider range, or read the live feed once the market runs.
            </div>
        );
    }

    const rising = series[series.length - 1].close >= series[0].close;
    const stroke = rising ? "var(--green)" : "var(--red)";
    const active = hover ? series[hover.index] : series[series.length - 1];

    // Five price levels top to bottom, five time ticks left to right. Both are derived
    // from the same series as the path, so they cannot disagree with it.
    const levels = [1, 0.75, 0.5, 0.25, 0];
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((fraction) => series[Math.round(fraction * (series.length - 1))]);

    return (
        <div className="tv-chart">
            <div className="tv-plot" style={{ height }}>
                <div className="tv-yaxis">
                    {levels.map((fraction) => (
                        <span key={fraction}>{priceLabel(shape.high - (shape.high - shape.low) * (1 - fraction), shape.digits)}</span>
                    ))}
                </div>
                <div
                    className="tv-canvas"
                    onMouseLeave={() => setHover(null)}
                    onMouseMove={(event) => {
                        const rect = event.currentTarget.getBoundingClientRect();
                        if (rect.width === 0) return;
                        const ratio = Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1);
                        setHover({ index: Math.round(ratio * (series.length - 1)), percent: ratio * 100 });
                    }}
                >
                    <svg viewBox={`0 0 ${WIDTH} ${height}`} preserveAspectRatio="none" role="img" aria-label={label}>
                        <defs>
                            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor={stroke} stopOpacity="0.22" />
                                <stop offset="100%" stopColor={stroke} stopOpacity="0.01" />
                            </linearGradient>
                        </defs>
                        {levels.map((fraction) => {
                            const y = 8 + (height - 16) * (1 - fraction);
                            return (
                                <line
                                    key={fraction}
                                    x1={0}
                                    x2={WIDTH}
                                    y1={y}
                                    y2={y}
                                    stroke="var(--line)"
                                    strokeWidth={1}
                                    strokeDasharray={fraction === 0 ? undefined : "4 6"}
                                    vectorEffect="non-scaling-stroke"
                                />
                            );
                        })}
                        <path d={shape.area} fill={`url(#${gradientId})`} />
                        <path
                            d={shape.path}
                            fill="none"
                            stroke={stroke}
                            strokeWidth={2}
                            vectorEffect="non-scaling-stroke"
                            strokeLinejoin="round"
                            strokeLinecap="round"
                        />
                        <line
                            x1={shape.line.x1}
                            x2={shape.line.x2}
                            y1={shape.line.y1}
                            y2={shape.line.y2}
                            stroke={stroke}
                            strokeWidth={1}
                            strokeDasharray="3 5"
                            opacity={0.45}
                            vectorEffect="non-scaling-stroke"
                        />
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
                    <div className={`tv-tooltip ${hover ? "visible" : "hidden"}`} style={{ left: `${hover?.percent ?? 0}%` }}>
                        <strong>{priceLabel(active.close, shape.digits)}</strong>
                        <span>{timeLabel(active.t)}</span>
                        <span>Vol {formatVolume(active.volume)}</span>
                    </div>
                </div>
            </div>

            <div className="tv-vol-row">
                <div className="tv-vol-axis">Vol</div>
                <svg className="tv-vol" viewBox={`0 0 ${WIDTH} ${VOLUME_HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
                    {shape.volumes.map((bar, index) => (
                        <rect
                            key={index}
                            x={bar.x}
                            y={VOLUME_HEIGHT - bar.height}
                            width={bar.width}
                            height={bar.height}
                            fill={bar.up ? "var(--green)" : "var(--red)"}
                            opacity={0.22}
                        />
                    ))}
                </svg>
            </div>

            <div className="tv-vol-legend">
                <span>Volume · shares the price timeline</span>
            </div>
            <div className="tv-xaxis">
                {ticks.map((point, index) => (
                    <span key={`${point.t}-${index}`}>{timeLabel(point.t)}</span>
                ))}
            </div>
        </div>
    );
}
