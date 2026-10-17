from uuid import uuid4

import pytest

from app.main import parse_subscription


def test_subscription_matches_market_proto_defaults():
    instrument_id = str(uuid4())
    assert parse_subscription({"instrument_ids": [instrument_id]}, 20) == ([instrument_id], 1, 0)


@pytest.mark.parametrize(
    "payload",
    [
        {"instrument_ids": []},
        {"instrument_ids": ["not-a-uuid"]},
        {"instrument_ids": [str(uuid4())] * 2},
        {"instrument_ids": [str(uuid4())], "depth": 2},
        {"instrument_ids": [str(uuid4())], "from_sequence": True},
    ],
)
def test_subscription_rejects_invalid_or_unsupported_values(payload):
    with pytest.raises(ValueError):
        parse_subscription(payload, 20)


def test_subscription_enforces_configured_instrument_limit():
    payload = {"instrument_ids": [str(uuid4()), str(uuid4())]}
    with pytest.raises(ValueError):
        parse_subscription(payload, 1)