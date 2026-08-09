import time

from app.models.market_state import MarketState

from market_data.candle_service import CandleService
from indicators.indicator_engine import IndicatorEngine
from app.services.symbol_service import symbol_service

class MarketStateService:

    def __init__(self):
        self.symbol =  symbol_service
        self.candles = CandleService()
        self.indicators = IndicatorEngine()

    def build(self):

        end = int(time.time())
        start = end - (500 * 60)

        symbol = self.symbol.current()

        print("=" * 60)
        print("MARKET STATE SYMBOL :", symbol)
        print("=" * 60)
        
        candles = self.candles.history(
            symbol,
            "1m",
            start,
            end,
        )

       

        

        if not candles:

            return MarketState(

                symbol=self.symbol.current(),
                price=0,

                rsi=None,
                macd=None,

                ema20=None,
                ema50=None,
                sma20=None,

                volume=None,

                atr=None,
                adx=None,

                funding=None,
                open_interest=None,

                vwap=None,
                momentum=None,
                bollinger=None,

                recommendation="WAIT",
                confidence=0,
            )

        ind = self.indicators.calculate(candles)
        print("=" * 50)
        print("LATEST PRICE:", candles[-1]["close"])
        print("RSI:", ind.get("rsi14"))
        print("EMA20:", ind.get("ema20"))
        print("MACD:", ind.get("macd"))
        print("=" * 50)

        symbol = self.symbol.current()
        return MarketState(

            symbol=symbol,

            price=float(candles[-1]["close"]),

            rsi=ind.get("rsi14"),
            macd=ind.get("macd"),

            ema20=ind.get("ema20"),
            ema50=ind.get("ema50"),
            sma20=ind.get("sma20"),

            volume=float(candles[-1]["volume"]),

            atr=ind.get("atr14"),
            adx=ind.get("adx14"),

            funding=None,
            open_interest=None,

            vwap=ind.get("vwap"),
            momentum=ind.get("momentum"),
            bollinger=ind.get("bollinger"),

            recommendation="WAIT",
            confidence=0,
        )