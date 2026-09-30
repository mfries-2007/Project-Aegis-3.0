"""BTCUSD Bollinger+RSI Reversion — per-symbol mould.

BTC evidence: BTC breaches the 20/2 band on momentum bursts; the
classic 35/65 RSI filter lets band-scraping chop through on BTC's
1m tape, so the BTC mould tightens the RSI filter (30/70) and demands
a deeper breach (0.35 ATR) before firing.
"""

from strategy.bb_rsi_reversion import BollingerRSIReversionStrategy


class BTCBBRSIReversion(BollingerRSIReversionStrategy):

    name = "BTC BB RSI Reversion"

    RSI_FILTER_BUY = 30
    RSI_FILTER_SELL = 70
    MIN_BREACH_ATR = 0.35
    STOP_BAND_PAD = 0.6
