from market_data.market_feed import MarketFeed


class _Ticker:
    def ticker(self, symbol):
        return {"symbol": symbol, "close": "100"}


class _OrderBook:
    def by_product_id(self, product_id):
        return {"product_id": product_id, "buy": []}


class _Candles:
    def history(self, symbol, resolution, start, end):
        return [{"time": start, "close": 100.0}]


def test_market_feed_caches_a_complete_snapshot():
    feed = MarketFeed()
    feed.ticker = _Ticker()
    feed.orderbook = _OrderBook()
    feed.candles = _Candles()

    feed.update_symbol("BTCUSDT", 27)

    cached = feed.cache_snapshot()["symbols"]["BTCUSDT"]
    assert cached["ticker"]["close"] == "100"
    assert cached["orderbook"]["product_id"] == 27
    assert cached["candles"]["1m"][0]["close"] == 100.0
