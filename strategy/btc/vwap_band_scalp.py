"""BTCUSD VWAP Band Scalp — per-symbol mould of the band reversion.

BTC evidence: BTC's 1m noise is larger, so the band excursion must be
deeper (2.8 ATR vs the 2.5 default) and RSI exhaustion stricter to
filter BTC's band-scraping chop. Same 5m-ATR 1R geometry as the shared
engine (the high-winrate shape).
"""

from strategy.vwap_band_scalp import VWAPBandScalpStrategy


class BTCVWAPBandScalp(VWAPBandScalpStrategy):

    name = "BTC VWAP Band Scalp"

    BAND_ATR = 2.8
    RSI_EXHAUST_BUY = 28
    RSI_EXHAUST_SELL = 72
    STRETCH_ATR_MIN = 1.1
    STOP_ATR_MULT = 1.5
    TP_R = 1.0
