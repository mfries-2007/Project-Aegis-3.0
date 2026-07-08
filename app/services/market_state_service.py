from app.models.market_state import MarketState


class MarketStateService:

    def build(self):

        return MarketState(

            symbol="BTCUSDT",

            price=0,

            rsi=None,

            macd=None,

            ema20=None,

            ema50=None,

            volume=None,

            atr=None,

            adx=None,

            funding=None,

            open_interest=None,

            recommendation="WAIT",

            confidence=0,
        )