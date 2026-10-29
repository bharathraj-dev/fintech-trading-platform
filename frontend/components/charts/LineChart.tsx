type Point = { t: number; v: number };

/**
 * Downsample by stride. A fifteen-year daily series is ~3,900 points; drawing all
 * of them costs nothing on the server but makes the path string huge, so keep the
 * visible resolution near the pixel width.
 */
function sample(points: Point[], target = 420): Point[] {
    if (points.length <= target) return points;
    const stride = Math.ceil(points.length / target);
    const sampled = points.filter((_, index) => index % stride === 0);
    const last = points[points.length - 1];
    if (sampled[sampled.length - 1] !== last) sampled.push(last);
    return sampled;
}

export function LineChart({
    points,
    height = 280,
    label,
}: {
    points: Point[];
    height?: number;
    label?: string;
}) {
    const values = points.map((p) => p.v).filter(Number.isFinite);
    if (values.length < 2) {
        return (
            <div className="chart-empty" role="status">
                No price history yet. Seed it with <code>make seed-history</code>.
            </div>
        );
    }

    const series = sample(points);
    const low = Math.min(...values);
    const high = Math.max(...values);
    const span = high - low || 1;
    const width = 1000;
    const pad = 8;
    const plot = height - pad * 2;

    const x = (index: number) => (index / (series.length - 1)) * width;
    const y = (value: number) => pad + plot - ((value - low) / span) * plot;

    const line = series.map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(2)},${y(point.v).toFixed(2)}`).join(" ");
    const area = `${line} L${width},${height - pad} L0,${height - pad} Z`;
    const rising = series[series.length - 1].v >= series[0].v;
    const stroke = rising ? "var(--green)" : "var(--red, #b4453a)";

    const firstYear = new Date(series[0].t).getUTCFullYear();
    const lastYear = new Date(series[series.length - 1].t).getUTCFullYear();

    return (
        <div className="line-chart">
            <svg
                viewBox={`0 0 ${width} ${height}`}
                preserveAspectRatio="none"
                role="img"
                aria-label={label || "Price history"}
            >
                {[0, 0.5, 1].map((fraction) => (
                    <line
                        key={fraction}
                        x1={0}
                        x2={width}
                        y1={pad + plot * fraction}
                        y2={pad + plot * fraction}
                        stroke="var(--line)"
                        strokeWidth={1}
                        vectorEffect="non-scaling-stroke"
                    />
                ))}
                <path d={area} fill={stroke} opacity={0.10} />
                <path
                    d={line}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={2}
                    vectorEffect="non-scaling-stroke"
                    strokeLinejoin="round"
                    strokeLinecap="round"
                />
            </svg>
            <div className="line-chart-axis">
                <span>{firstYear}</span>
                <span>{((firstYear + lastYear) / 2).toFixed(0)}</span>
                <span>{lastYear}</span>
            </div>
        </div>
    );
}
