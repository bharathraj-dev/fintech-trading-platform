from uuid import uuid4

import pytest

from app.main import parse_subscription


def test_subscription_matches_market_proto_defaults():
    instrument_id = str(uuid4())
    # No `from_sequence` means "follow the live tail". It must stay `None` rather than
    # collapsing to 0: 0 asks for a full replay, which the stream cannot serve once it
    # has advanced, and that rejected every browser connection outright.
    assert parse_subscription({"instrument_ids": [instrument_id]}, 20) == ([instrument_id], 1, None)


def test_subscription_keeps_an_explicit_sequence():
    instrument_id = str(uuid4())
    assert parse_subscription({"instrument_ids": [instrument_id], "from_sequence": 7}, 20) == (
        [instrument_id],
        1,
        7,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"instrument_ids": []},
        {"instrument_ids": ["not-a-uuid"]},
        {"instrument_ids": [str(uuid4())] * 2},
        {"instrument_ids": [str(uuid4())], "depth": 25},
        {"instrument_ids": [str(uuid4())], "depth": -1},
        {"instrument_ids": [str(uuid4())], "from_sequence": True},
    ],
)
def test_subscription_rejects_invalid_or_unsupported_values(payload):
    with pytest.raises(ValueError):
        parse_subscription(payload, 20)


def test_subscription_accepts_valid_depth():
    instrument_id = str(uuid4())
    ids, depth, seq = parse_subscription({"instrument_ids": [instrument_id], "depth": 10}, 20)
    assert ids == [instrument_id]
    assert depth == 10
    assert seq is None


def test_subscription_enforces_configured_instrument_limit():
    payload = {"instrument_ids": [str(uuid4()), str(uuid4())]}
    with pytest.raises(ValueError):
        parse_subscription(payload, 1)