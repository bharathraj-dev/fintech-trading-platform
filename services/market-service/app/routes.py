from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from database.models import Instrument, MarketCandle, MarketTick
from simulator.market_contract import candle_payload, tick_payload

from .schemas import InstrumentMarketResponse, MarketCandleResponse, MarketSnapshotResponse

router = APIRouter(prefix="/api/market", tags=["market"])


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


def _latest_ticks(session: Session):
    latest = (
        select(
            MarketTick.instrument_id.label("instrument_id"),
            func.max(MarketTick.sequence).label("sequence"),
        )
        .group_by(MarketTick.instrument_id)
        .subquery()
    )
    return session.scalars(
        select(MarketTick).join(
            latest,
            and_(
                MarketTick.instrument_id == latest.c.instrument_id,
                MarketTick.sequence == latest.c.sequence,
            ),
        )
    ).all()


@router.get("/instruments", response_model=list[InstrumentMarketResponse])
def list_instruments(
    status: Literal["active", "halted", "suspended", "delisted"] | None = None,
    venue: str | None = Query(default=None, min_length=1, max_length=64),
    session: Session = Depends(get_session),
):
    query = select(Instrument).order_by(Instrument.symbol)
    if status:
        query = query.where(Instrument.status == status)
    if venue:
        query = query.where(Instrument.venue == venue)
    instruments = session.scalars(query).all()
    latest_by_id = {tick.instrument_id: tick for tick in _latest_ticks(session)}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    responses = []
    for instrument in instruments:
        latest = latest_by_id.get(instrument.id)
        first = None
        if latest:
            first = session.scalar(
                select(MarketTick.last_price)
                .where(
                    MarketTick.instrument_id == instrument.id,
                    MarketTick.event_time >= cutoff,
                    MarketTick.event_time <= latest.event_time,
                )
                .order_by(MarketTick.event_time)
                .limit(1)
            )
        change = None
        if latest and first and first > 0:
            change = ((latest.last_price - first) / first * Decimal("100")).quantize(Decimal("0.00000001"))
        responses.append(
            InstrumentMarketResponse(
                instrument_id=instrument.id,
                symbol=instrument.symbol,
                base_asset=instrument.base_asset,
                quote_asset=instrument.quote_asset,
                status=instrument.status,
                bid_price=latest.bid_price if latest else None,
                ask_price=latest.ask_price if latest else None,
                spread=latest.ask_price - latest.bid_price if latest else None,
                last_price=latest.last_price if latest else None,
                volume_24h=latest.volume_24h if latest else None,
                price_change_24h=change,
            )
        )
    return responses


@router.get("/snapshot/{instrument_id}", response_model=MarketSnapshotResponse)
def get_snapshot(instrument_id: UUID, session: Session = Depends(get_session)):
    instrument = session.get(Instrument, instrument_id)
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    tick = session.scalar(
        select(MarketTick)
        .where(MarketTick.instrument_id == instrument_id)
        .order_by(MarketTick.sequence.desc())
        .limit(1)
    )
    if tick is None:
        raise HTTPException(status_code=503, detail="Market data is not available yet")
    payload = tick_payload(tick, instrument.symbol)
    payload["spread"] = format(tick.ask_price - tick.bid_price, "f")
    return payload


@router.get("/candles/{instrument_id}", response_model=list[MarketCandleResponse])
def get_candles(
    instrument_id: UUID,
    interval: Literal["1m", "5m", "1h", "1d"] = "1m",
    # Fifteen years of daily bars is ~3,900 rows, so the ceiling has to clear that
    # while intraday reads stay small.
    limit: int = Query(default=120, ge=1, le=6000),
    from_time: datetime | None = None,
    to_time: datetime | None = None,
    session: Session = Depends(get_session),
):
    instrument = session.get(Instrument, instrument_id)
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    if from_time and from_time.tzinfo is None or to_time and to_time.tzinfo is None:
        raise HTTPException(status_code=422, detail="Candle range timestamps must include a timezone")
    if from_time and to_time and from_time > to_time:
        raise HTTPException(status_code=422, detail="from_time must not be later than to_time")

    query = select(MarketCandle).where(
        MarketCandle.instrument_id == instrument_id,
        MarketCandle.interval == interval,
    )
    if from_time:
        query = query.where(MarketCandle.open_time >= from_time.astimezone(timezone.utc))
    if to_time:
        query = query.where(MarketCandle.open_time <= to_time.astimezone(timezone.utc))
    candles = list(session.scalars(query.order_by(MarketCandle.open_time.desc()).limit(limit)).all())
    candles.reverse()
    return [MarketCandleResponse.model_validate(candle_payload(candle, instrument.symbol)) for candle in candles]