"""Policy for comparing positions against wallet holdings.

The repair itself needs a database, so these tests pin the decision: which pairs are
compared, which are deliberately skipped, and which way the quantity has to move.
"""

from decimal import Decimal
from uuid import uuid4

from app.reconcile import Drift, find_drift

BTC_INSTRUMENT = uuid4()
ETH_INSTRUMENT = uuid4()
ACCOUNT = uuid4()


def base_maps():
    return {BTC_INSTRUMENT: "BTC", ETH_INSTRUMENT: "ETH"}, {"BTC": BTC_INSTRUMENT, "ETH": ETH_INSTRUMENT}


def test_matching_quantity_reports_nothing():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift(
        {(ACCOUNT, BTC_INSTRUMENT): Decimal("2")},
        {(ACCOUNT, "BTC"): Decimal("2.00000000")},
        base_by_instrument,
        instrument_by_base,
    )

    assert drifts == []


def test_holding_above_the_recorded_quantity_is_drift():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift(
        {(ACCOUNT, BTC_INSTRUMENT): Decimal("1")},
        {(ACCOUNT, "BTC"): Decimal("3")},
        base_by_instrument,
        instrument_by_base,
    )

    assert drifts == [
        Drift(account_id=ACCOUNT, instrument_id=BTC_INSTRUMENT, base_asset="BTC", recorded=Decimal("1"), held=Decimal("3"))
    ]


def test_holding_below_the_recorded_quantity_is_drift():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift(
        {(ACCOUNT, BTC_INSTRUMENT): Decimal("1")},
        {(ACCOUNT, "BTC"): Decimal("0.6")},
        base_by_instrument,
        instrument_by_base,
    )

    assert len(drifts) == 1
    assert (drifts[0].recorded, drifts[0].held) == (Decimal("1"), Decimal("0.6"))


def test_position_without_any_wallet_holding_has_to_go_to_zero():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift(
        {(ACCOUNT, ETH_INSTRUMENT): Decimal("4")},
        {},
        base_by_instrument,
        instrument_by_base,
    )

    assert len(drifts) == 1
    assert (drifts[0].base_asset, drifts[0].recorded, drifts[0].held) == ("ETH", Decimal("4"), Decimal("0"))


def test_holding_without_a_position_row_is_drift_from_zero():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift({}, {(ACCOUNT, "BTC"): Decimal("2")}, base_by_instrument, instrument_by_base)

    assert len(drifts) == 1
    assert (drifts[0].instrument_id, drifts[0].recorded, drifts[0].held) == (BTC_INSTRUMENT, Decimal("0"), Decimal("2"))


def test_asset_that_maps_to_no_instrument_is_ignored():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift({}, {(ACCOUNT, "USD"): Decimal("5000")}, base_by_instrument, instrument_by_base)

    assert drifts == [], "quote-asset cash is not a position"


def test_account_with_settlement_in_flight_is_skipped():
    base_by_instrument, instrument_by_base = base_maps()

    drifts = find_drift(
        {(ACCOUNT, BTC_INSTRUMENT): Decimal("1")},
        {(ACCOUNT, "BTC"): Decimal("0")},
        base_by_instrument,
        instrument_by_base,
        frozenset({ACCOUNT}),
    )

    assert drifts == [], "the wallet debits before the portfolio is credited, so mid-settlement short is expected"


def test_base_asset_without_a_single_instrument_is_ignored():
    drifts = find_drift({}, {(ACCOUNT, "BTC"): Decimal("2")}, {}, {})

    assert drifts == [], "an ambiguous base asset cannot be attributed to one instrument"
