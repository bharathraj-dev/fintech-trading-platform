"use client";

import { AppShell } from "../../components/AppShell";
import { PriceChart } from "../../components/charts/PriceChart";
import { OrderBook } from "../../components/orderbook/OrderBook";
import { Card } from "../../components/ui/Card";
import { ContractNotice } from "../../components/ui/ContractNotice";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Instrument } from "../../lib/types";

export default function MarketsPage() {
    const instruments: Instrument[] = []; const history: string[] = [];
    return <AppShell><header className="topbar"><div><div className="eyebrow">Live simulated feed</div><h1>Markets</h1><p className="muted">All prices are simulated and will be supplied by the public market gateway.</p></div><StatusBadge value="unavailable" /></header><ContractNotice dependency="market REST and WebSocket schemas" /><Card title="Instrument board"><div className="table-wrap"><table><thead><tr><th>Symbol</th><th>Last</th><th>Bid</th><th>Ask</th><th>Spread</th><th>Change</th><th>Volume</th><th>Status</th></tr></thead><tbody>{instruments.map((instrument) => <tr key={instrument.instrument_id}><td>{instrument.symbol}</td><td>{instrument.last_price ?? "--"}</td><td>{instrument.bid_price ?? "--"}</td><td>{instrument.ask_price ?? "--"}</td><td>{instrument.spread ?? "--"}</td><td>{instrument.price_change_24h ?? "--"}</td><td>{instrument.volume_24h ?? "--"}</td><td><StatusBadge value={instrument.status ?? "unknown"} /></td></tr>)}</tbody></table><ContractNotice dependency="market instrument list response" /></div></Card><div className="grid grid-2" style={{ marginTop: 16 }}><Card title="Simulated price history"><PriceChart values={history} /><ContractNotice dependency="market historical-data response" /></Card><Card title="Order book"><OrderBook bids={[]} asks={[]} /><ContractNotice dependency="market order-book message schema" /></Card></div></AppShell>;
}