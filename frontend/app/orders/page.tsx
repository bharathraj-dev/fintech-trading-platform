"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { OrderForm } from "../../components/trading/OrderForm";
import { OrderHistory } from "../../components/trading/OrderHistory";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { Instrument, Order } from "../../lib/types";

export default function OrdersPage() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    const [instrumentsResult, ordersResult] = await Promise.allSettled([
      api.getInstruments(),
      api.getOrders(),
    ]);

    if (instrumentsResult.status === "fulfilled") {
      setInstruments(instrumentsResult.value);
    }
    if (ordersResult.status === "fulfilled") {
      setOrders(ordersResult.value);
    }

    const failed = [
      instrumentsResult.status === "rejected" ? "instruments" : null,
      ordersResult.status === "rejected" ? "order history" : null,
    ].filter((part): part is string => part !== null);
    setLoadError(failed.length > 0 ? `Could not load ${failed.join(" or ")}.` : null);
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
    const interval = setInterval(loadData, 4000);
    return () => clearInterval(interval);
  }, [loadData]);

  async function retryLoad() {
    setLoading(true);
    await loadData();
  }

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
      ) : loadError ? (
        <Card title="Orders unavailable" eyebrow="Could not load">
          <p className="error" role="alert">
            {loadError}
          </p>
          <p className="muted">Nothing was changed. Try again, or sign out and back in.</p>
          <div className="form-row">
            <Button className="secondary" onClick={retryLoad}>
              Try again
            </Button>
          </div>
        </Card>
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
