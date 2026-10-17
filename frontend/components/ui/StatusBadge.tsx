export function StatusBadge({ value }: { value: string }) {
    const good = ["OPEN", "FILLED", "CONNECTED", "APPROVED", "ACTIVE"].includes(value.toUpperCase());
    const bad = ["ERROR", "REJECTED", "CANCELLED", "CLOSED"].includes(value.toUpperCase());
    return <span className={`badge ${good ? "good" : bad ? "bad" : ""}`}>{value}</span>;
}