"""ETHUSD RSI(2) Scalp Reversion — per-symbol mould of the Connors engine.

ETH mould rationale: ETH mean-reverts faster than BTC (round-5 ETH
data: every structure stop-out was a full -1R, i.e. ETH overshots then
snaps), so the entry can be shallower and the hold shorter than BTC's.
Shallower extremes (RSI2 < 12 / > 88), tighter stretch bar (1.0 ATR),
slightly tighter stop (1.4x 5m ATR). Same 1R target — the high-winrate
geometry that turns frequency into paid-out winrate.
"""

from strategy.rsi_reversion import RSIScalpReversionStrategy


class ETHRSIReversion(RSIScalpReversionStrategy):

    name = "ETH RSI Reversion"

    # ETH mould: faster mean reversion -> shallower extremes fire more.
    RSI_EXTREME_BUY = 12
    RSI_EXTREME_SELL = 88
    STRETCH_ATR_MIN = 1.0
    STOP_ATR_MULT = 1.4
    TP_R = 1.0
