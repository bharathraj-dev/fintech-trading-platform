from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class InstrumentMarketResponse(BaseModel):
    instrument_id: UUID
    symbol: str
    base_asset: str
    quote_asset: str
    status: str
    bid_price: Decimal | None = None
    ask_price: Decimal | None = None
    spread: Decimal | None = None
    last_price: Decimal | None = None
    volume_24h: Decimal | None = None
    price_change_24h: Decimal | None = None


class MarketSnapshotResponse(BaseModel):
    tick_id: UUID
    instrument_id: UUID
    symbol: str
    bid_price: Decimal
    ask_price: Decimal
    spread: Decimal
    last_price: Decimal
    bid_quantity: Decimal
    ask_quantity: Decimal
    last_quantity: Decimal
    volume_24h: Decimal
    high_24h: Decimal
    low_24h: Decimal
    event_time: datetime
    source: str
    sequence: int


class MarketCandleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    instrument_id: UUID
    symbol: str
    interval: Literal["1m", "5m", "1h", "1d"]
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    tick_count: int