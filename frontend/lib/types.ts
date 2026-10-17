export type DecimalValue = string;

export type Instrument = { instrument_id: string; symbol: string; base_asset: string; quote_asset: string; status?: string; bid_price?: DecimalValue; ask_price?: DecimalValue; spread?: DecimalValue; last_price?: DecimalValue; volume_24h?: DecimalValue; price_change_24h?: DecimalValue };
export type Position = { instrument_id: string; symbol?: string; quantity: DecimalValue; average_entry_price: DecimalValue; mark_price: DecimalValue; market_value: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue };
export type Balance = { asset: string; available: DecimalValue; locked: DecimalValue; total: DecimalValue };
export type Order = { order_id: string; symbol?: string; instrument_id: string; side: "BUY" | "SELL" | string; type: string; quantity: DecimalValue; limit_price?: DecimalValue; executed_quantity?: DecimalValue; state: string; created_at?: string };
export type Portfolio = { portfolio_value: DecimalValue; available_cash: DecimalValue; total_exposure: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue; positions: Position[] };