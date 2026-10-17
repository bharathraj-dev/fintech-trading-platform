"use client";

import { AppShell } from "../../components/AppShell";
import { PositionTable } from "../../components/portfolio/PositionTable";
import { Card } from "../../components/ui/Card";
import { ContractNotice } from "../../components/ui/ContractNotice";
import type { Balance, Portfolio, Position } from "../../lib/types";

export default function PortfolioPage() {
    const portfolio: Portfolio | undefined = undefined; const positions: Position[] = []; const balances: Balance[] = [];
    return <AppShell><header className="topbar"><div><div className="eyebrow">Authoritative account state</div><h1>Portfolio</h1><p className="muted">Values will be returned by portfolio and wallet services; this client will not recalculate them.</p></div></header><ContractNotice dependency="portfolio and wallet REST schemas" /><div className="grid grid-4"><Card className="metric" eyebrow="Portfolio value"><strong>{portfolio?.portfolio_value ?? "--"}</strong></Card><Card className="metric" eyebrow="Total exposure"><strong>{portfolio?.total_exposure ?? "--"}</strong></Card><Card className="metric" eyebrow="Realized P/L"><strong>{portfolio?.realized_pnl ?? "--"}</strong></Card><Card className="metric" eyebrow="Unrealized P/L"><strong>{portfolio?.unrealized_pnl ?? "--"}</strong></Card></div><Card title="Positions"><PositionTable positions={positions} /><ContractNotice dependency="portfolio position response" /></Card><Card title="Wallet balances"><div className="table-wrap"><table><thead><tr><th>Asset</th><th>Available</th><th>Locked</th><th>Total</th></tr></thead><tbody>{balances.map((balance) => <tr key={balance.asset}><td>{balance.asset}</td><td>{balance.available}</td><td>{balance.locked}</td><td>{balance.total}</td></tr>)}</tbody></table></div><ContractNotice dependency="wallet balance response" /></Card></AppShell>;
}