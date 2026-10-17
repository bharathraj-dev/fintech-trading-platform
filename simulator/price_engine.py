from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256


@dataclass(frozen=True)
class PriceQuote:
	bid_price: Decimal
	ask_price: Decimal
	last_price: Decimal
	bid_quantity: Decimal
	ask_quantity: Decimal
	last_quantity: Decimal


def generate_quote(
	seed: str,
	symbol: str,
	sequence: int,
	previous_price: Decimal,
	price_increment: Decimal,
	quantity_increment: Decimal,
) -> PriceQuote:
	if not seed or not symbol:
		raise ValueError("Seed and symbol are required")
	if sequence < 1 or previous_price <= 0 or price_increment <= 0 or quantity_increment <= 0:
		raise ValueError("Sequence, prices, and increments must be positive")
	if previous_price % price_increment != 0:
		raise ValueError("Previous price must align to the price increment")

	entropy = sha256(f"{seed}\0{symbol}\0{sequence}".encode("utf-8")).digest()
	previous_ticks = int(previous_price / price_increment)
	movement_ticks = int.from_bytes(entropy[0:2], "big") % 17 - 8
	last_ticks = max(1, previous_ticks + movement_ticks)
	spread_ticks = 1 + entropy[2] % 3
	bid_ticks = max(1, last_ticks - spread_ticks)
	ask_ticks = last_ticks + spread_ticks

	bid_size_ticks = 1 + int.from_bytes(entropy[3:5], "big") % 100
	ask_size_ticks = 1 + int.from_bytes(entropy[5:7], "big") % 100
	last_size_ticks = 1 + int.from_bytes(entropy[7:9], "big") % 20
	return PriceQuote(
		bid_price=price_increment * bid_ticks,
		ask_price=price_increment * ask_ticks,
		last_price=price_increment * last_ticks,
		bid_quantity=quantity_increment * bid_size_ticks,
		ask_quantity=quantity_increment * ask_size_ticks,
		last_quantity=quantity_increment * last_size_ticks,
	)
