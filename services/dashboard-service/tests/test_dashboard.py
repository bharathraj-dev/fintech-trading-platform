from app.schema import schema


def test_dashboard_graphql_schema_execution():
    query = """
    query {
        dashboard {
            portfolioValue
            availableCash
            positionsCount
            riskStatus
        }
        marketOverview {
            symbol
        }
    }
    """
    context = {"session": None, "user_id": None}
    result = schema.execute(query, context_value=context)
    assert result.errors is None
    assert result.data is not None
    assert "dashboard" in result.data
    assert result.data["dashboard"]["riskStatus"] == "NORMAL"


def test_anonymous_request_has_no_user():
    from app.auth import resolve_user_id

    assert resolve_user_id("", object()) is None


def test_valid_bearer_token_resolves_the_user():
    from uuid import uuid4

    from app.auth import resolve_user_id

    user_id = uuid4()

    class TokenManager:
        def decode(self, token):
            assert token == "good-token"
            return {"sub": str(user_id)}

    assert resolve_user_id("Bearer good-token", TokenManager()) == user_id


def test_malformed_authorization_header_is_refused():
    import pytest

    from app.auth import AuthError, resolve_user_id

    with pytest.raises(AuthError, match="Bearer"):
        resolve_user_id("Basic abc", object())


def test_expired_or_invalid_token_is_refused():
    import pytest

    from app.auth import AuthError, resolve_user_id

    class TokenManager:
        def decode(self, token):
            raise ValueError("signature mismatch")

    with pytest.raises(AuthError, match="Invalid or expired token"):
        resolve_user_id("Bearer stale-token", TokenManager())
