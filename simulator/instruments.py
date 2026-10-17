from dataclasses import dataclass
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5


@dataclass(frozen=True)
class SimulatedInstrument:
	symbol: str
	base_asset: str
	quote_asset: str
	initial_price: Decimal
	price_increment: Decimal
	quantity_increment: Decimal
	minimum_order_quantity: Decimal
	maximum_order_quantity: Decimal
	venue: str = "SIMULATED"

	@property
	def instrument_id(self) -> UUID:
		return uuid5(NAMESPACE_URL, f"fintech-simulator:{self.symbol}")

	def __post_init__(self) -> None:
		if not self.symbol or not self.base_asset or not self.quote_asset:
			raise ValueError("Instrument symbol and assets are required")
		if min(self.initial_price, self.price_increment, self.quantity_increment, self.minimum_order_quantity) <= 0:
			raise ValueError("Price, increments, and minimum quantity must be positive")
		if self.maximum_order_quantity < self.minimum_order_quantity:
			raise ValueError("Maximum quantity cannot be below minimum quantity")


SIMULATED_INSTRUMENTS = (
	SimulatedInstrument(
		symbol="BTC-USD",
		base_asset="BTC",
		quote_asset="USD",
		initial_price=Decimal("65000.00000000"),
		price_increment=Decimal("0.01000000"),
		quantity_increment=Decimal("0.00010000"),
		minimum_order_quantity=Decimal("0.00010000"),
		maximum_order_quantity=Decimal("10.00000000"),
	),
	SimulatedInstrument(
		symbol="ETH-USD",
		base_asset="ETH",
		quote_asset="USD",
		initial_price=Decimal("3200.00000000"),
		price_increment=Decimal("0.01000000"),
		quantity_increment=Decimal("0.00100000"),
		minimum_order_quantity=Decimal("0.00100000"),
		maximum_order_quantity=Decimal("100.00000000"),
	),
	SimulatedInstrument(
		symbol="AAPL-USD",
		base_asset="AAPL",
		quote_asset="USD",
		initial_price=Decimal("220.00000000"),
		price_increment=Decimal("0.01000000"),
		quantity_increment=Decimal("0.01000000"),
		minimum_order_quantity=Decimal("0.01000000"),
		maximum_order_quantity=Decimal("10000.00000000"),
	),
)


def get_simulated_instruments() -> tuple[SimulatedInstrument, ...]:
	return SIMULATED_INSTRUMENTS
