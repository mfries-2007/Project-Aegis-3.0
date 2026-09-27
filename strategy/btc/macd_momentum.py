"""BTCUSD MACD Momentum — strategy/macd_momentum.py tuned for BTC.

This is the literal per-symbol file (operator spec, 2026-09-27): BTC's
MACD is edited HERE, ETH's in strategy/eth/macd_momentum.py. The shared
class supplies the signal logic; this file carries BTC's tuning and its
own evidence trail so symbol changes never leak across markets.

BTC evidence (round exports, 09-26/27): scalp n=15 WR 40% net +4.79,
swing n=21 WR 38% net +0.87 — the cross-event repair + zero-line filter
work on BTC's trending character; floors stay at the production levels.
"""

from strategy.macd_momentum import MACDMomentumStrategy


class BTCMACDMomentum(MACDMomentumStrategy):

    # Keeps the efficiency table and journal audit trail symbol-honest.
    name = "BTC MACD Momentum"

    # BTC tuning: ATR multiple widened one notch vs the shared 1.25 —
    # BTC's 1m noise spikes stop out the shared geometry on choppy
    # hours (round-4 scalp: 3 stopped inside 15 min on the shared 1.25).
    STOP_ATR_MULT = 1.4
    TP_R = 2.0
