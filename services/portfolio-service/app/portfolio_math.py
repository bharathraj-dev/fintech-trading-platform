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
    inventory_after: Decimal | None = None,
) -> PositionValues:
    if side not in {"buy", "sell"}:
        raise PortfolioMathError("Execution side must be buy or sell")
    if not quantity.is_finite() or not price.is_finite() or quantity <= ZERO or price <= ZERO:
        raise PortfolioMathError("Execution quantity and price must be positive finite decimals")

    previous = current or PositionValues(ZERO, ZERO, ZERO)
    if previous.quantity < ZERO:
        raise PortfolioMathError("Short positions are not supported in the simulated spot portfolio")
    previous = _apply_confirmed_level(previous, side, quantity, price, inventory_after)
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


def _apply_confirmed_level(
    previous: PositionValues,
    side: str,
    quantity: Decimal,
    price: Decimal,
    inventory_after: Decimal | None,
) -> PositionValues:
    """Adopt a holding level the wallet already moved but the book never recorded.

    A base asset credited straight into the wallet never produced a position row, so
    the first sale of it would otherwise look like an unbacked short. The caller only
    reports this level after the wallet applied the execution, which makes the implied
    pre-trade level authoritative. Units adopted this way are priced at the fill
    itself, so only the level is corrected and no profit is invented.
    """
    if inventory_after is None:
        return previous
    if not inventory_after.is_finite() or inventory_after < ZERO:
        raise PortfolioMathError("Confirmed inventory level must be a non-negative finite decimal")
    opening = inventory_after + quantity if side == "sell" else inventory_after - quantity
    if opening < ZERO:
        raise PortfolioMathError("Confirmed inventory level contradicts the execution")
    if opening <= previous.quantity:
        return previous
    carried_cost = (
        previous.quantity * previous.average_entry_price + (opening - previous.quantity) * price
    )
    average_price = (carried_cost / opening).quantize(SCALE, rounding=ROUND_HALF_EVEN)
    return PositionValues(opening, average_price, previous.realized_pnl)