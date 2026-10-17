import type { DecimalValue } from "../../lib/types";

type Level = { price: DecimalValue; quantity: DecimalValue };
export function OrderBook({ bids, asks }: { bids: Level[]; asks: Level[] }) {
    return <div className="grid grid-2"><div><h3 className="success">Bids</h3><table><thead><tr><th>Price</th><th>Quantity</th></tr></thead><tbody>{bids.map((level, index) => <tr key={`bid-${index}`}><td>{level.price}</td><td>{level.quantity}</td></tr>)}</tbody></table></div><div><h3 className="error">Asks</h3><table><thead><tr><th>Price</th><th>Quantity</th></tr></thead><tbody>{asks.map((level, index) => <tr key={`ask-${index}`}><td>{level.price}</td><td>{level.quantity}</td></tr>)}</tbody></table></div></div>;
}