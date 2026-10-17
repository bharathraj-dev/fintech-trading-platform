"use client";

import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { ContractNotice } from "../../components/ui/ContractNotice";
import { StatusBadge } from "../../components/ui/StatusBadge";

export default function DashboardPage() {
    return <AppShell><header className="topbar"><div><div className="eyebrow">Overview / simulated environment</div><h1>Good morning, trader.</h1><p className="muted">Authoritative values will appear after the dashboard contract is implemented.</p></div><StatusBadge value="unavailable" /></header><ContractNotice dependency="dashboard GraphQL schema and market WebSocket schema" /><div className="grid grid-4"><Card className="metric" eyebrow="Portfolio value"><strong>--</strong></Card><Card className="metric" eyebrow="Available cash"><strong>--</strong></Card><Card className="metric" eyebrow="Positions"><strong>--</strong></Card><Card className="metric" eyebrow="Risk status"><strong><StatusBadge value="unavailable" /></strong></Card></div><div className="grid grid-2" style={{ marginTop: 16 }}><Card title="Market overview"><ContractNotice dependency="market-data contract" /><a className="button secondary" href="/markets">Open markets</a></Card><Card title="Recent executions"><ContractNotice dependency="order and execution contract" /><a className="button secondary" href="/orders">Review orders</a></Card></div></AppShell>;
}