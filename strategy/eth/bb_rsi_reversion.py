"""ETHUSD Bollinger+RSI Reversion — per-symbol mould.

ETH evidence: ETH band excursions overextend further than BTC's before
reverting (round-5 ETH scalp: overshoot-then-snap was the dominant
loss mode of trend entries — the mirror edge for reversion). The ETH
mould keeps the standard 35/65 filter but pads the stop wider
(0.8 ATR) because ETH's snap-back often tests the breach once more
before reversing.
"""

from strategy.bb_rsi_reversion import BollingerRSIReversionStrategy


class ETHBBRSIReversion(BollingerRSIReversionStrategy):

    name = "ETH BB RSI Reversion"

    RSI_FILTER_BUY = 35
    RSI_FILTER_SELL = 65
    MIN_BREACH_ATR = 0.25
    STOP_BAND_PAD = 0.8
