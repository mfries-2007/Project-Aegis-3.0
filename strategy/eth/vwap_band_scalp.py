"""ETHUSD VWAP Band Scalp — per-symbol mould of the band reversion.

ETH evidence: ETH's intraday rhythm respects VWAP more cleanly than
BTC (round-5: ETH scalp reverts were the profitable cells) — a
shallower band (2.3 ATR) with a looser RSI stamp fires earlier on
ETH's cleaner stretches. Geometry unchanged pending its own evidence.
"""

from strategy.vwap_band_scalp import VWAPBandScalpStrategy


class ETHVWAPBandScalp(VWAPBandScalpStrategy):

    name = "ETH VWAP Band Scalp"

    BAND_ATR = 2.3
    RSI_EXHAUST_BUY = 32
    RSI_EXHAUST_SELL = 68
    STRETCH_ATR_MIN = 0.9
    STOP_ATR_MULT = 1.5
    TP_R = 1.0
