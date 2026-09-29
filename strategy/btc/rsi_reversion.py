"""BTCUSD RSI(2) Scalp Reversion — per-symbol mould of the Connors engine.

BTC evidence for the mould: BTC scalp mean-reverts harder than ETH —
round-5 BTC scalp 81+ band PF 2.06 (vs ETH 1.16), and BTC's hourly
rhythm mean-reverts cleanly. Slightly deeper entry extremes (RSI2 < 8)
and a wider stretch bar than the shared default: BTC 1m noise is
larger, so the reversion must be more stretched to be real. Stop
1.5x 5m ATR, 1R target — the high-winrate geometry.
"""

from strategy.rsi_reversion import RSIScalpReversionStrategy


class BTCRSIReversion(RSIScalpReversionStrategy):

    name = "BTC RSI Reversion"

    # BTC mould: deeper extremes, wider stretch (1m noise is larger).
    RSI_EXTREME_BUY = 8
    RSI_EXTREME_SELL = 92
    STRETCH_ATR_MIN = 1.4
    STOP_ATR_MULT = 1.5
    TP_R = 1.0
