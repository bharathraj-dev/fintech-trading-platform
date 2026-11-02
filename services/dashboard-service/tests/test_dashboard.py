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
