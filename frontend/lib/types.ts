export type DecimalValue = string;

export type Instrument = { instrument_id: string; symbol: string; base_asset: string; quote_asset: string; status?: string; bid_price?: DecimalValue; ask_price?: DecimalValue; spread?: DecimalValue; last_price?: DecimalValue; volume_24h?: DecimalValue; price_change_24h?: DecimalValue };
export type Position = { instrument_id: string; symbol?: string; quantity: DecimalValue; average_entry_price: DecimalValue; mark_price: DecimalValue; market_value: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue };
export type Balance = { asset: string; available: DecimalValue; locked: DecimalValue; total: DecimalValue };
export type Order = { order_id: string; symbol?: string; instrument_id: string; side: "BUY" | "SELL" | string; type: string; quantity: DecimalValue; limit_price?: DecimalValue; executed_quantity?: DecimalValue; state: string; revision?: number; replaces_order_id?: string | null; created_at?: string };
export type Portfolio = { portfolio_value: DecimalValue; available_cash: DecimalValue; total_exposure: DecimalValue; realized_pnl: DecimalValue; unrealized_pnl: DecimalValue; positions: Position[] };

export type UserProfile = { id: string; username: string; email: string; display_name?: string | null; status: string; role?: "trader" | "admin" | string; kyc_status: string; created_at: string };

// The auth service answers with its own user shape: no kyc_status, because it does not
// own that record.
export type AuthUser = { id: string; username: string; email: string; status: string; role?: "trader" | "admin" | string; email_verified_at?: string | null; created_at: string };

// Shared with the chart components: the candle feed and the daily history endpoint
// return the same rows.
export type Candle = { open_time: string; open?: string | number; high?: string | number; low?: string | number; close: string | number; volume?: string | number };

// The snapshot endpoint may send a level as [price, quantity] or as an object, so both
// shapes are accepted and normalised at the call site.
export type RawPriceLevel = [DecimalValue, DecimalValue] | { price: DecimalValue; quantity: DecimalValue; order_count?: number };

export type MarketSnapshot = { instrument_id?: string; sequence?: number; event_time?: string; last_price?: DecimalValue; bids?: RawPriceLevel[]; asks?: RawPriceLevel[] };

// The GraphQL dashboard service uses camelCase where the REST services use snake_case.
export type GraphqlPosition = { instrumentId: string; symbol?: string; quantity: DecimalValue; averageEntryPrice: DecimalValue; markPrice: DecimalValue; marketValue: DecimalValue; realizedPnl: DecimalValue; unrealizedPnl: DecimalValue };

export type KycSubmission = { legal_name: string; date_of_birth: string; country: string; document_type: "passport" | "national_id" | "drivers_license"; document_number: string };

export type KycRecord = { id: string; legal_name: string; country: string; document_type: string; document_last4: string; status: string; reviewer_note?: string | null; submitted_at: string; reviewed_at?: string | null };

export type KycStatus = { user_id: string; kyc_status: string; submission?: KycRecord | null };

// The operator queue joins the submission to the user row so the reviewer can act
// without resolving a UUID by hand.
export type KycQueueItem = {
  id: string;
  user_id: string;
  username: string;
  email: string;
  user_status: string;
  legal_name: string;
  country: string;
  document_type: string;
  document_last4: string;
  status: string;
  reviewer_note?: string | null;
  submitted_at: string;
  reviewed_at?: string | null;
};

export type NotificationItem = {
  id: string;
  event_type: string;
  title: string;
  message: string;
  result: string;
  resource_type?: string | null;
  resource_id?: string | null;
  created_at: string;
};

export type NotificationFeed = {
  notifications: NotificationItem[];
  next_before?: string | null;
};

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