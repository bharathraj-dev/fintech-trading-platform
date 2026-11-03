"use client";

import { useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { OrderForm } from "../../components/trading/OrderForm";
import { OrderHistory } from "../../components/trading/OrderHistory";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { Instrument, Order } from "../../lib/types";

export default function OrdersPage() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);

  async function loadData() {
    try {
      const [insts, ords] = await Promise.all([
        api.getInstruments().catch(() => []),
        api.getOrders().catch(() => []),
      ]);
      setInstruments(insts);
      setOrders(ords);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
    const interval = setInterval(loadData, 4000);
    return () => clearInterval(interval);
  }, []);

  async function handleCancel(orderId: string) {
    await api.cancelOrder(orderId);
    await loadData();
  }

  async function handleAmend(orderId: string, changes: { quantity: string; limit_price?: string }) {
    // The replacement is a new order, so the list has to be reloaded rather than
    // patched: the amended row's id, revision and state all change.
    await api.amendOrder(orderId, changes);
    await loadData();
  }

  return (
    <AppShell>
      <header className="topbar">
        <div>
          <div className="eyebrow">Execution control</div>
          <h1>Orders</h1>
          <p className="muted">Manage and monitor live orders, executions, and idempotency guarantees.</p>
        </div>
      </header>

      {loading ? (
        <Loading />
      ) : (
        <div className="grid grid-2">
          <Card title="New order">
            <OrderForm instruments={instruments} />
          </Card>
          <Card title="Order history">
            <OrderHistory orders={orders} onCancel={handleCancel} onAmend={handleAmend} />
          </Card>
        </div>
      )}
    </AppShell>
  );
}
