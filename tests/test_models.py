from app.models.dashboard_data import DashboardData


def test_dashboard_data_preserves_supplied_values():
    data = DashboardData(
        symbol="BTCUSDT", price=105000.0, rsi=62.5, ema=104800.0,
        sma=104300.0, macd=145.8, recommendation="BUY", score=84,
        confidence="HIGH", balance=10000.0,
    )

    assert data.symbol == "BTCUSDT"
    assert data.recommendation == "BUY"
    assert data.balance == 10000.0
