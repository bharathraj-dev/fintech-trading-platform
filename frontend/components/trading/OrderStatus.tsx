import type { Order } from "../../lib/types";
import { StatusBadge } from "../ui/StatusBadge";

export function OrderStatus({ order }: { order: Order }) { return <div><StatusBadge value={order.state} /><span className="muted"> {order.order_id}</span></div>; }