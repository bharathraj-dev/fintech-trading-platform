export function StatusBadge({ value }: { value: string }) {
    const state = value.toUpperCase();
    const good = [
        "OPEN",
        "FILLED",
        "CONNECTED",
        "APPROVED",
        "ACTIVE",
        "ACCEPTED",
        "PARTIALLY_FILLED",
        "HEALTHY",
    ].includes(state);
    const bad = [
        "ERROR",
        "REJECTED",
        "CANCELLED",
        "CLOSED",
        "EXPIRED",
        "FAILED",
        "WARNING",
        "DEGRADED",
        "DISCONNECTED",
        "UNAVAILABLE",
        "UNBALANCED",
        "HALTED",
    ].includes(state);
    return <span className={`badge ${good ? "good" : bad ? "bad" : ""}`}>{value}</span>;
}
