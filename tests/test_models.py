from app.models import DashboardData


def main():

    d = DashboardData(
        symbol="BTCUSDT",
        price=None,
        rsi=None,
        ema=None,
        sma=None,
        macd=None,
        recommendation=None,
        score=None,
        confidence=None,
        balance=None,
    )

    print(d)
    print(d.price)
    print(d.recommendation)


if __name__ == "__main__":
    main()