from exchange.market import MarketService


def main():
    market = MarketService()

    book = market.orderbook(27)

    print(book)


if __name__ == "__main__":
    main()
