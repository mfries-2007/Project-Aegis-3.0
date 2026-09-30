"""ETHUSD Keltner Squeeze — per-symbol mould.

ETH evidence: ETH expansion moves travel further per unit ATR than
BTC's (round-6 ETH ADX with 1:2 geometry went net-positive on BOTH
modes — ETH trends follow through). The ETH mould keeps the standard
coil but targets 2.5R instead of 2R — harvesting ETH's extra travel.
"""

from strategy.keltner_squeeze import KeltnerSqueezeStrategy


class ETHKeltnerSqueeze(KeltnerSqueezeStrategy):

    name = "ETH Keltner Squeeze"

    COIL_PERIOD = 10
    MOMENTUM_MIN = 1.0
    CHANNEL_ATR = 1.5
    STOP_ATR_MULT = 1.25
    TP_R = 2.5
