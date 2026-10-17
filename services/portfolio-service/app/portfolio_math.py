from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN


ZERO = Decimal("0")
SCALE = Decimal("0.00000001")


class PortfolioMathError(ValueError):
    pass


@dataclass(frozen=True)
class PositionValues:
    quantity: Decimal
    average_entry_price: Decimal
    realized_pnl: Decimal


def apply_fill(
    current: PositionValues | None,
    side: str,
    quantity: Decimal,
    price: Decimal,
) -> PositionValues:
    if side not in {"buy", "sell"}:
        raise PortfolioMathError("Execution side must be buy or sell")
    if not quantity.is_finite() or not price.is_finite() or quantity <= ZERO or price <= ZERO:
        raise PortfolioMathError("Execution quantity and price must be positive finite decimals")

    previous = current or PositionValues(ZERO, ZERO, ZERO)
    if previous.quantity < ZERO:
        raise PortfolioMathError("Short positions are not supported in the simulated spot portfolio")
    if side == "buy":
        new_quantity = previous.quantity + quantity
        weighted_cost = previous.quantity * previous.average_entry_price + quantity * price
        average_price = (weighted_cost / new_quantity).quantize(SCALE, rounding=ROUND_HALF_EVEN)
        return PositionValues(new_quantity, average_price, previous.realized_pnl)

    if quantity > previous.quantity:
        raise PortfolioMathError("Sell execution exceeds available long inventory")
    realized_pnl = previous.realized_pnl + (price - previous.average_entry_price) * quantity
    remaining_quantity = previous.quantity - quantity
    average_price = ZERO if remaining_quantity == ZERO else previous.average_entry_price
    return PositionValues(remaining_quantity, average_price, realized_pnl.quantize(SCALE, rounding=ROUND_HALF_EVEN))