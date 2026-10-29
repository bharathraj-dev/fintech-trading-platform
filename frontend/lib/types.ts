export type DecimalValue = string;

export type Instrument = { instrument_id: string; symbol: string; base_asset: string; quote_asset: string; status?: string; bid_price?: DecimalValue; ask_price?: DecimalValue; spread?: DecimalValue; last_price?: DecimalValue; volume_24h?: DecimalValue; price_change_24h?: DecimalValue };
export type Position = { instrument_id: string; symbol?: string; quantity: DecimalValue; average_entry_price: DecimalValue; mark_price: DecimalValue; market_value: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue };
export type Balance = { asset: string; available: DecimalValue; locked: DecimalValue; total: DecimalValue };
export type Order = { order_id: string; symbol?: string; instrument_id: string; side: "BUY" | "SELL" | string; type: string; quantity: DecimalValue; limit_price?: DecimalValue; executed_quantity?: DecimalValue; state: string; created_at?: string };
export type Portfolio = { portfolio_value: DecimalValue; available_cash: DecimalValue; total_exposure: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue; positions: Position[] };

export type UserProfile = { id: string; username: string; email: string; display_name?: string | null; status: string; role?: "trader" | "admin" | string; kyc_status: string; created_at: string };

export type KycSubmission = { legal_name: string; date_of_birth: string; country: string; document_type: "passport" | "national_id" | "drivers_license"; document_number: string };

export type KycRecord = { id: string; legal_name: string; country: string; document_type: string; document_last4: string; status: string; reviewer_note?: string | null; submitted_at: string; reviewed_at?: string | null };

export type KycStatus = { user_id: string; kyc_status: string; submission?: KycRecord | null };

export type FundingTransaction = { id: string; asset: string; direction: "deposit" | "withdrawal" | string; amount: DecimalValue; status: string; reference?: string | null; created_at: string };

export type FundingResult = { transaction_id: string; asset: string; direction: string; amount: DecimalValue; status: string; balance: Balance; replayed: boolean; processed_at: string };

export type WithdrawalReview = {
  transaction_id: string;
  user_id: string;
  username: string;
  email: string;
  asset: string;
  amount: DecimalValue;
  reference?: string | null;
  status: string;
  correlation_id?: string | null;
  created_at: string;
  reviewed_at?: string | null;
  reviewer_note?: string | null;
};

export type AuditEvent = {
  id: string;
  event_type: string;
  actor_user_id?: string | null;
  resource_type?: string | null;
  resource_id?: string | null;
  correlation_id?: string | null;
  result: string;
  metadata?: Record<string, unknown> | null;
  created_at: string;
};