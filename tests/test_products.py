from exchange.market import MarketService
import time


def main():
    market = MarketService()

    end = int(time.time())
    start = end - 3600

    candles = market.candles(
        "BTCUSD",
        "1m",
        start,
        end,
    )

    print(type(candles))
    print(len(candles))

    print(candles[:5])


if __name__ == "__main__":
    main()
