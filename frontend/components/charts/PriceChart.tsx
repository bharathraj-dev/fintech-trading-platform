export function PriceChart({ values }: { values: string[] }) {
    const numericValues = values.map((value) => Number(value)).filter(Number.isFinite);
    const peak = Math.max(...numericValues, 1);
    return <div className="chart" aria-label="Live simulated price history">{values.map((value, index) => <div className="bar" key={`${index}-${value}`} style={{ height: `${Math.max(4, (Number(value) / peak) * 100)}%` }} title={value} />)}</div>;
}