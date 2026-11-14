from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING


SCALE = Decimal("0.0001")
ZERO = Decimal("0")


@dataclass(frozen=True)
class RiskPolicy:
    maximum_leverage: Decimal
    maximum_drawdown: Decimal
    maximum_position_value: Decimal
    maximum_order_value: Decimal
    trading_enabled: bool
    policy_version: str


@dataclass(frozen=True)
class InstrumentRules:
    status: str
    minimum_order_quantity: Decimal
    maximum_order_quantity: Decimal
    quantity_increment: Decimal
    price_increment: Decimal
    allow_short: bool = True


@dataclass(frozen=True)
class OrderRiskInput:
    account_status: str
    side: str
    order_type: str
    time_in_force: str
    quantity: Decimal
    limit_price: Decimal | None
    stop_price: Decimal | None
    mark_price: Decimal
    available_margin: Decimal
    account_equity: Decimal
    current_exposure: Decimal
    current_position_quantity: Decimal
    current_drawdown: Decimal
    market_data_at: datetime


@dataclass(frozen=True)
class RiskResult:
    decision: str
    failure_code: str | None
    failure_message: str
    required_margin: Decimal
    projected_exposure: Decimal
    projected_leverage: Decimal
    projected_drawdown: Decimal


def _round_up(value: Decimal) -> Decimal:
    return value.quantize(SCALE, rounding=ROUND_CEILING)


def _rejected(code: str, message: str, exposure: Decimal = ZERO, leverage: Decimal = ZERO, drawdown: Decimal = ZERO) -> RiskResult:
    return RiskResult("rejected", code, message, ZERO, exposure, leverage, drawdown)


def _is_increment_multiple(value: Decimal, increment: Decimal) -> bool:
    return increment > ZERO and value % increment == ZERO


def _project_drawdown(current_drawdown: Decimal, account_equity: Decimal, potential_loss: Decimal) -> Decimal:
    """Drawdown after the new position can lose its full notional.

    Drawdown is a fraction of peak equity, so the peak is recovered from the
    current equity and drawdown. The new order is then marked down by its notional
    value, which is the worst case for a spot position and the only projection the
    evaluator has enough information to defend. Previously the projected value was
    just the current one, so the limit could only catch a breach that already
    existed and a large new order never moved it.
    """
    if account_equity <= ZERO:
        return Decimal("1.0000")
    bounded_drawdown = min(max(current_drawdown, ZERO), Decimal("1"))
    peak_equity = account_equity if bounded_drawdown >= Decimal("1") else account_equity / (Decimal("1") - bounded_drawdown)
    projected_equity = max(account_equity - potential_loss, ZERO)
    return _round_up(Decimal("1") - projected_equity / peak_equity)


def evaluate_order(
    order: OrderRiskInput,
    instrument: InstrumentRules,
    policy: RiskPolicy | None,
    now: datetime,
    market_data_max_age: timedelta,
) -> RiskResult:
    if order.account_status != "active":
        return _rejected("RISK_FAILURE_CODE_ACCOUNT_SUSPENDED", "Account is not active")
    if instrument.status != "active":
        return _rejected("RISK_FAILURE_CODE_INSTRUMENT_RESTRICTED", "Instrument is not available for trading")
    if policy is None:
        return _rejected("RISK_FAILURE_CODE_POLICY_UNAVAILABLE", "No effective risk policy is configured")
    if not policy.trading_enabled:
        return _rejected("RISK_FAILURE_CODE_TRADING_DISABLED", "Trading is disabled by the effective risk policy")

    decimal_inputs = (
        order.quantity,
        order.mark_price,
        order.available_margin,
        order.account_equity,
        order.current_exposure,
        order.current_position_quantity,
        order.current_drawdown,
    )
    optional_prices = (order.limit_price, order.stop_price)
    if any(not value.is_finite() for value in decimal_inputs) or any(
        value is not None and not value.is_finite() for value in optional_prices
    ):
        return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Order contains a non-finite decimal value")
    if order.quantity <= ZERO:
        return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Order quantity must be positive")
    if order.mark_price <= ZERO:
        return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "A positive market reference price is required")
    if order.available_margin < ZERO or order.account_equity <= ZERO or order.current_exposure < ZERO:
        return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Account risk values are invalid")
    if order.current_drawdown < ZERO:
        return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Current drawdown cannot be negative")

    market_data_at = order.market_data_at
    if market_data_at.tzinfo is None:
        market_data_at = market_data_at.replace(tzinfo=timezone.utc)
    if market_data_at > now + timedelta(seconds=1) or now - market_data_at > market_data_max_age:
        return _rejected("RISK_FAILURE_CODE_STALE_MARKET_DATA", "Market data is stale or has an invalid timestamp")

    if (
        order.side not in {"buy", "sell"}
        or order.order_type not in {"market", "limit", "stop_limit"}
        or order.time_in_force not in {"gtc", "ioc", "fok", "day"}
    ):
        return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Order side, type, or time in force is invalid")
    if order.quantity < instrument.minimum_order_quantity or order.quantity > instrument.maximum_order_quantity:
        return _rejected("RISK_FAILURE_CODE_QUANTITY_LIMIT", "Order quantity is outside the instrument limits")
    if not _is_increment_multiple(order.quantity, instrument.quantity_increment):
        return _rejected("RISK_FAILURE_CODE_QUANTITY_LIMIT", "Order quantity does not match the instrument increment")

    if order.order_type == "market":
        if order.limit_price is not None or order.stop_price is not None:
            return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Market orders cannot include limit or stop prices")
        valuation_price = order.mark_price
    else:
        if order.limit_price is None or order.limit_price <= ZERO:
            return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "Limit orders require a positive limit price")
        if not _is_increment_multiple(order.limit_price, instrument.price_increment):
            return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "Limit price does not match the instrument increment")
        valuation_price = order.limit_price
        if order.order_type == "stop_limit":
            if order.stop_price is None or order.stop_price <= ZERO:
                return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "Stop-limit orders require a positive stop price")
            if not _is_increment_multiple(order.stop_price, instrument.price_increment):
                return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "Stop price does not match the instrument increment")
            if (order.side == "buy" and order.limit_price < order.stop_price) or (
                order.side == "sell" and order.limit_price > order.stop_price
            ):
                return _rejected("RISK_FAILURE_CODE_INVALID_PRICE", "Stop and limit prices are inconsistent with the order side")
        elif order.stop_price is not None:
            return _rejected("RISK_FAILURE_CODE_INVALID_ORDER", "Limit orders cannot include a stop price")

    if policy.maximum_leverage <= ZERO or policy.maximum_drawdown < ZERO:
        return _rejected("RISK_FAILURE_CODE_POLICY_UNAVAILABLE", "Risk policy contains invalid limits")

    order_value = _round_up(order.quantity * valuation_price)
    projected_exposure = _round_up(order.current_exposure + order_value)
    projected_leverage = _round_up(projected_exposure / order.account_equity)
    projected_drawdown = _project_drawdown(order.current_drawdown, order.account_equity, order_value)
    required_margin = _round_up(order_value / policy.maximum_leverage)

    if policy.maximum_order_value <= ZERO or order_value > policy.maximum_order_value:
        return _rejected("RISK_FAILURE_CODE_ORDER_VALUE_LIMIT", "Order value exceeds the configured limit", projected_exposure, projected_leverage, projected_drawdown)

    signed_quantity = order.quantity if order.side == "buy" else -order.quantity
    projected_position_quantity = order.current_position_quantity + signed_quantity
    if not instrument.allow_short and projected_position_quantity < ZERO:
        return _rejected(
            "RISK_FAILURE_CODE_POSITION_LIMIT",
            "Instrument is spot-only and does not permit short positions",
            projected_exposure,
            projected_leverage,
            projected_drawdown,
        )
    projected_position_value = _round_up(abs(projected_position_quantity) * order.mark_price)
    if policy.maximum_position_value <= ZERO or projected_position_value > policy.maximum_position_value:
        return _rejected("RISK_FAILURE_CODE_POSITION_LIMIT", "Projected position exceeds the configured limit", projected_exposure, projected_leverage, projected_drawdown)
    if projected_exposure > order.account_equity * policy.maximum_leverage:
        return _rejected("RISK_FAILURE_CODE_LEVERAGE_LIMIT", "Projected portfolio leverage exceeds the configured limit", projected_exposure, projected_leverage, projected_drawdown)
    if projected_drawdown > policy.maximum_drawdown:
        return _rejected("RISK_FAILURE_CODE_DRAWDOWN_LIMIT", "Current drawdown exceeds the configured limit", projected_exposure, projected_leverage, projected_drawdown)
    if order.available_margin < required_margin:
        return RiskResult(
            "rejected",
            "RISK_FAILURE_CODE_INSUFFICIENT_MARGIN",
            "Available margin is below the required order margin",
            required_margin,
            projected_exposure,
            projected_leverage,
            projected_drawdown,
        )

    return RiskResult(
        "approved",
        None,
        "",
        required_margin,
        projected_exposure,
        projected_leverage,
        projected_drawdown,
    )


def parse_decimal(value: str, scale: int) -> Decimal:
    if not value or scale < 0 or scale > 4:
        raise ValueError("Decimal value or scale is invalid")
    try:
        parsed = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Decimal value is invalid") from error
    if not parsed.is_finite():
        raise ValueError("Decimal value exceeds NUMERIC(24,4) precision")
    # The is_finite() check above makes this an int; typeshed still types the exponent as
    # int | Literal['n', 'N', 'F'], so narrow it instead of comparing the union.
    exponent = parsed.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ValueError("Decimal value exceeds NUMERIC(24,4) precision")
    if (
        exponent < -4
        or len(parsed.as_tuple().digits) > 24
        or abs(parsed) >= Decimal("100000000000000000000")
    ):
        raise ValueError("Decimal value exceeds NUMERIC(24,4) precision")
    if exponent < -scale:
        raise ValueError("Decimal value has more fractional digits than its declared scale")
    return parsed