from market_data.market_feed import MarketFeed
from market_data.product_mapper import ProductMapper

feed = MarketFeed()

mapper = ProductMapper()

symbol = "BTCUSDT"

product_id = mapper.product_id(symbol)

print("Product ID:", product_id)

feed.update_symbol(
    symbol,
    product_id,
)

snapshot = feed.cache_snapshot()

print(snapshot["symbols"][symbol]["ticker"])

print()

print(snapshot["symbols"][symbol]["orderbook"])

print()

print(snapshot["symbols"][symbol]["candles"]["1m"][:2])