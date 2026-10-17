import type { Position } from "../../lib/types";

export function PositionTable({ positions }: { positions: Position[] }) {
    return <div className="table-wrap"><table><thead><tr><th>Instrument</th><th>Quantity</th><th>Average</th><th>Mark</th><th>Value</th><th>Unrealized P/L</th></tr></thead><tbody>{positions.map((position) => <tr key={position.instrument_id}><td>{position.symbol ?? position.instrument_id}</td><td>{position.quantity}</td><td>{position.average_entry_price}</td><td>{position.mark_price}</td><td>{position.market_value}</td><td className={Number(position.unrealized_pnl) >= 0 ? "success" : "error"}>{position.unrealized_pnl}</td></tr>)}</tbody></table>{positions.length === 0 && <p className="muted">No positions returned by the portfolio service.</p>}</div>;
}