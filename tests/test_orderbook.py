from exchange.market import MarketService

market = MarketService()

book = market.orderbook(27)

print(book)