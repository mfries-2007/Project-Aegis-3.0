"""BTCUSD Keltner Squeeze — per-symbol mould.

BTC evidence: BTC coils longer before expanding (round-4/5 squeeze
cells fired on 10-bar coils but BTC's best breakouts came from longer
compressions) — the BTC mould uses a 14-bar coil and requires 1.2 ATR
of expansion momentum, trading frequency for hit quality.
"""

from strategy.keltner_squeeze import KeltnerSqueezeStrategy


class BTCKeltnerSqueeze(KeltnerSqueezeStrategy):

    name = "BTC Keltner Squeeze"

    COIL_PERIOD = 14
    MOMENTUM_MIN = 1.2
    CHANNEL_ATR = 1.5
    STOP_ATR_MULT = 1.25
    TP_R = 2.0
