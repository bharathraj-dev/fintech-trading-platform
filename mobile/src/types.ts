export type DecimalValue = string;

export type Instrument = {
  instrument_id: string;
  symbol: string;
  base_asset: string;
  quote_asset: string;
  status?: string;
  bid_price?: DecimalValue;
  ask_price?: DecimalValue;
  spread?: DecimalValue;
  last_price?: DecimalValue;
  volume_24h?: DecimalValue;
  price_change_24h?: DecimalValue;
};

export type Candle = {
  open_time: string;
  open?: string | number;
  high?: string | number;
  low?: string | number;
  close: string | number;
  volume?: string | number;
};

export type Order = {
  order_id: string;
  symbol?: string;
  instrument_id: string;
  side: string;
  type: string;
  quantity: DecimalValue;
  limit_price?: DecimalValue;
  executed_quantity?: DecimalValue;
  state: string;
  revision?: number;
  created_at?: string;
};

export type Balance = {
  asset: string;
  available: DecimalValue;
  locked: DecimalValue;
  total: DecimalValue;
};

export type Position = {
  instrumentId: string;
  symbol?: string;
  quantity: DecimalValue;
  averageEntryPrice: DecimalValue;
  markPrice: DecimalValue;
  marketValue: DecimalValue;
  realizedPnl: DecimalValue;
  unrealizedPnl: DecimalValue;
};

export type Dashboard = {
  dashboard: {
    portfolioValue: DecimalValue;
    availableCash: DecimalValue;
    positionsCount: number;
    realizedPnl: DecimalValue;
    unrealizedPnl?: DecimalValue;
    totalExposure?: DecimalValue;
  };
  positions: Position[];
};

export type AuthUser = {
  id: string;
  username: string;
  email: string;
  status: string;
  role?: string;
  email_verified_at?: string | null;
  created_at?: string;
};

export type UserProfile = {
  id: string;
  username: string;
  email: string;
  display_name?: string | null;
  status: string;
  role?: string;
  kyc_status: string;
  created_at: string;
};

export type KycStatus = {
  user_id: string;
  kyc_status: string;
  submission?: {
    legal_name: string;
    country: string;
    document_type: string;
    document_last4: string;
    status: string;
    reviewer_note?: string | null;
    submitted_at: string;
  } | null;
};

export type NotificationItem = {
  id: string;
  event_type: string;
  title: string;
  message: string;
  result: string;
  created_at: string;
};

export type NotificationFeed = {
  notifications: NotificationItem[];
  next_before?: string | null;
};

export type FundingTransaction = {
  id: string;
  asset: string;
  direction: string;
  amount: DecimalValue;
  status: string;
  reference?: string | null;
  created_at: string;
};

export type AgentReply = {
  answer: string;
  provider: string;
  intent: string;
  tools: string[];
  suggestions: string[];
};

export type SessionTokens = {
  access_token: string;
  refresh_token: string;
  expires_at?: string;
  refresh_expires_at?: string;
  user: AuthUser;
};

/// The published policy pages. The app renders the server's HTML rather than a copy,
/// so a policy change never needs an app release.
export type LegalPath = "/privacy" | "/terms" | "/support";

export type RawPriceLevel = [DecimalValue, DecimalValue] | { price: DecimalValue; quantity: DecimalValue; order_count?: number };

export type MarketSnapshot = {
  instrument_id?: string;
  sequence?: number;
  event_time?: string;
  last_price?: DecimalValue;
  bids?: RawPriceLevel[];
  asks?: RawPriceLevel[];
};

export type MarketMessage =
  | { type: "tick"; instrument_id: string; bid_price: DecimalValue; ask_price: DecimalValue; last_price: DecimalValue; bid_quantity: DecimalValue; ask_quantity: DecimalValue; last_quantity: DecimalValue; volume_24h: DecimalValue; high_24h: DecimalValue; low_24h: DecimalValue; event_time: string; sequence: number }
  | { type: "order_book"; snapshot_id: string; instrument_id: string; event_time: string; sequence: number; bids: RawPriceLevel[]; asks: RawPriceLevel[] }
  | { type: "heartbeat"; server_time: string }
  | { type: "subscribed"; instrument_ids: string[]; depth: number; from_sequence: number | null }
  | { type: "unsubscribed"; instrument_ids: string[] }
  | { type: "pong" }
  | { type: "resync_required"; instrument_id: string; from_sequence: number; earliest_sequence: number };
