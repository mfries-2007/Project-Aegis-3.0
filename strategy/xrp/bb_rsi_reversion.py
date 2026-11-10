"""XRPUSD Bollinger+RSI Reversion — per-symbol mould.

Companion to strategy/xrp/rsi_reversion.py and the second engine of the
reversion family XRP was missing (see that file's header for the 50-day
measurement that motivated the port).

The two engines disagree on purpose: RSI(2) fires on a 2-bar stretch
(fastest, most trades), BB+RSI fires on a band breach (a slower, deeper
excursion). Together they cover two timescales of the same edge family,
and whichever survives the ladder carries the cell.

XRP mould: XRP's band excursions are shallower in ATR terms than ETH's,
so the RSI filter is a touch looser (38/62 vs 35/65) and the minimum
breach is smaller (0.20 ATR vs 0.25). The stop pad stays at the shared
0.6 ATR — XRP's snap-back usually retests the breach once, and a tighter
pad was measured to convert clean reversions into stop-outs.
"""

from strategy.bb_rsi_reversion import BollingerRSIReversionStrategy


class XRPBBRSIReversion(BollingerRSIReversionStrategy):

    name = "XRP BB RSI Reversion"

    RSI_FILTER_BUY = 38
    RSI_FILTER_SELL = 62
    MIN_BREACH_ATR = 0.20
    STOP_BAND_PAD = 0.6
