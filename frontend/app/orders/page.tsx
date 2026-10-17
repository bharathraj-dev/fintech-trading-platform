"use client";

import { AppShell } from "../../components/AppShell";
import { OrderForm } from "../../components/trading/OrderForm";
import { OrderHistory } from "../../components/trading/OrderHistory";
import { Card } from "../../components/ui/Card";
import { ContractNotice } from "../../components/ui/ContractNotice";
import type { Instrument, Order } from "../../lib/types";

export default function OrdersPage() {
    const instruments: Instrument[] = []; const orders: Order[] = [];
    return <AppShell><header className="topbar"><div><div className="eyebrow">Execution control</div><h1>Orders</h1><p className="muted">Every command will carry an idempotency key after the order contract is validated.</p></div></header><ContractNotice dependency="order REST schema, validation, idempotency, and cancellation routes" /><div className="grid grid-2"><Card title="New limit order"><OrderForm instruments={instruments} /></Card><Card title="Order history"><OrderHistory orders={orders} onCancel={async () => undefined} /><ContractNotice dependency="order history response" /></Card></div></AppShell>;
}