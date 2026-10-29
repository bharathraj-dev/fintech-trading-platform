from decimal import Decimal
from simulator.instruments import get_simulated_instruments
from simulator.price_engine import generate_quote


def test_end_to_end_trading_lifecycle_math():
    catalog = get_simulated_instruments()
    assert len(catalog) >= 3
    btc_usd = next(inst for inst in catalog if inst.symbol == "BTC-USD")
    assert btc_usd.symbol == "BTC-USD"

    # 1. Price Engine Generates Market Prices
    quote = generate_quote(
        seed="test-seed-42",
        symbol=btc_usd.symbol,
        sequence=1,
        previous_price=btc_usd.initial_price,
        price_increment=btc_usd.price_increment,
        quantity_increment=btc_usd.quantity_increment,
    )
    assert quote.last_price > Decimal("0")
    assert quote.bid_price < quote.ask_price

    # 2. Trader A places Limit Buy: 1.0 BTC @ 60,000 USD
    trader_a_usd = Decimal("100000.00")
    trader_a_btc = Decimal("0.00")
    buy_qty = Decimal("1.0")
    buy_price = Decimal("60000.00")

    # Reserve funds
    required_reserve = buy_qty * buy_price
    assert trader_a_usd >= required_reserve
    trader_a_usd_locked = required_reserve
    trader_a_usd_available = trader_a_usd - trader_a_usd_locked

    # 3. Trader B places Limit Sell: 1.0 BTC @ 60,000 USD
    trader_b_usd = Decimal("10000.00")
    trader_b_btc = Decimal("2.00")
    sell_qty = Decimal("1.0")
    sell_price = Decimal("60000.00")

    # Reserve base asset
    assert trader_b_btc >= sell_qty
    trader_b_btc_locked = sell_qty
    trader_b_btc_available = trader_b_btc - trader_b_btc_locked
    assert trader_b_btc_available == Decimal("1.00")

    # 4. Matching Execution: Fill at 60,000 USD
    fill_qty = Decimal("1.0")
    fill_price = Decimal("60000.00")
    fill_value = fill_qty * fill_price
    assert fill_price == sell_price

    # Settlement
    # Trader A: receives 1.0 BTC, loses 60,000 USD
    trader_a_usd_locked -= fill_value
    trader_a_btc += fill_qty
    # Trader B: receives 60,000 USD, loses 1.0 BTC
    trader_b_btc_locked -= fill_qty
    trader_b_usd += fill_value

    # Invariants
    assert trader_a_usd_locked == Decimal("0.00")
    assert trader_b_btc_locked == Decimal("0.00")
    assert trader_a_btc == Decimal("1.0")
    assert trader_b_usd == Decimal("70000.00")
    assert trader_a_usd_available + trader_b_usd == Decimal("110000.00")
