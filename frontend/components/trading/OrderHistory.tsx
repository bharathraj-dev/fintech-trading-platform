"use client";

import type { Order } from "../../lib/types";
import { Button } from "../ui/Button";
import { OrderStatus } from "./OrderStatus";

export function OrderHistory({ orders, onCancel }: { orders: Order[]; onCancel: (orderId: string) => Promise<void> }) {
    return <div className="table-wrap"><table><thead><tr><th>Order</th><th>Side</th><th>Quantity</th><th>Price</th><th>Status</th><th /></tr></thead><tbody>{orders.map((order) => <tr key={order.order_id}><td>{order.symbol ?? order.instrument_id}</td><td>{order.side}</td><td>{order.quantity}</td><td>{order.limit_price ?? "Market"}</td><td><OrderStatus order={order} /></td><td>{["OPEN", "ACCEPTED", "PARTIALLY_FILLED"].includes(order.state) && <Button className="danger" onClick={() => onCancel(order.order_id)}>Cancel</Button>}</td></tr>)}</tbody></table>{orders.length === 0 && <p className="muted">No orders returned by the order service.</p>}</div>;
}