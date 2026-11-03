"use client";

import { useState } from "react";
import type { Order } from "../../lib/types";
import { Button } from "../ui/Button";
import { ErrorState } from "../ui/ErrorState";
import { OrderStatus } from "./OrderStatus";

/// The order service compares states in lower case (`accepted`, `partially_filled`);
/// the cancel button used to test upper-case strings, so it never rendered at all.
const LIVE_STATES = ["accepted", "partially_filled", "open"];

export function OrderHistory({
  orders,
  onCancel,
  onAmend,
}: {
  orders: Order[];
  onCancel: (orderId: string) => Promise<void>;
  onAmend: (orderId: string, changes: { quantity: string; limit_price?: string }) => Promise<void>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [quantity, setQuantity] = useState("");
  const [price, setPrice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function begin(order: Order) {
    setEditing(order.order_id);
    setQuantity(order.quantity);
    setPrice(order.limit_price ?? "");
    setError("");
  }

  async function submit(order: Order) {
    setError("");
    if (!quantity || Number(quantity) <= 0) {
      setError("Quantity must be greater than zero.");
      return;
    }
    setBusy(true);
    try {
      await onAmend(order.order_id, { quantity, limit_price: price || undefined });
      setEditing(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Amend failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Order</th>
            <th>Side</th>
            <th>Quantity</th>
            <th>Price</th>
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {orders.map((order) => {
            const state = order.state.toLowerCase();
            const isEditing = editing === order.order_id;
            return (
              <tr key={order.order_id}>
                <td>
                  {order.symbol ?? order.instrument_id}
                  {(order.revision ?? 1) > 1 && <span className="badge"> rev {order.revision}</span>}
                  {order.replaces_order_id && (
                    <div className="muted">amends {order.replaces_order_id.slice(0, 8)}</div>
                  )}
                </td>
                <td>{order.side}</td>
                <td>
                  {isEditing ? (
                    <input
                      className="input"
                      inputMode="decimal"
                      value={quantity}
                      onChange={(event) => setQuantity(event.target.value)}
                    />
                  ) : (
                    <>
                      {order.quantity}
                      {Number(order.executed_quantity ?? 0) > 0 && (
                        <div className="muted">{order.executed_quantity} filled</div>
                      )}
                    </>
                  )}
                </td>
                <td>
                  {isEditing ? (
                    <input
                      className="input"
                      inputMode="decimal"
                      value={price}
                      onChange={(event) => setPrice(event.target.value)}
                      placeholder="Market"
                    />
                  ) : (
                    (order.limit_price ?? "Market")
                  )}
                </td>
                <td>
                  <OrderStatus order={order} />
                </td>
                <td>
                  {isEditing ? (
                    <div className="form-row">
                      <Button disabled={busy} onClick={() => submit(order)}>
                        {busy ? "Saving..." : "Save"}
                      </Button>
                      <Button className="secondary" disabled={busy} onClick={() => setEditing(null)}>
                        Discard
                      </Button>
                    </div>
                  ) : (
                    <div className="form-row">
                      {LIVE_STATES.includes(state) && (
                        <Button className="secondary" onClick={() => begin(order)}>
                          Amend
                        </Button>
                      )}
                      {LIVE_STATES.includes(state) && (
                        <Button className="danger" onClick={() => onCancel(order.order_id)}>
                          Cancel
                        </Button>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {error && <ErrorState message={error} />}
      {orders.length === 0 && <p className="muted">No orders returned by the order service.</p>}
      <p className="muted">
        An amend cancels the resting order and submits a replacement at the new size or price, because an
        exchange cannot resize an order without losing its place in the queue. The replacement carries the
        revision number and points back at the order it replaced; the original keeps its fills.
      </p>
    </div>
  );
}
