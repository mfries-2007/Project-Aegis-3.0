from app.models import DashboardData


def main():

    d = DashboardData(
        symbol="BTCUSDT",
        price=105000,
        rsi=62.5,
        ema=104800,
        sma=104300,
        macd=145.8,
        recommendation="BUY",
        score=84,
        confidence="HIGH",
        balance=10000,
    )

    print(d)
    print(d.price)
    print(d.recommendation)


if __name__ == "__main__":
    main()