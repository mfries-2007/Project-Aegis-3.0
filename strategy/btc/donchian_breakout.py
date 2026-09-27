"""BTCUSD Donchian Breakout — strategy/donchian_breakout.py tuned for BTC.

Literal per-symbol file (operator spec, 2026-09-27). BTC's Donchian is
edited HERE. Shared logic; BTC-specific constants + evidence below.

BTC evidence: the roster's flagship. Round-4: scalp n=18 WR 39% net
+5.19 (PF ~1.5), swing n=23 WR 43% net +5.48. The turtle 20-channel
works on BTC precisely because BTC trends for hours after a channel
break — the exact behavior the 09-27 ETH round showed ETH lacks.
"""

from strategy.donchian_breakout import DonchianBreakoutStrategy


class BTCDonchianBreakout(DonchianBreakoutStrategy):

    name = "BTC Donchian Breakout"

    # BTC keeps the turtle geometry: the shared constants were already
    # validated on BTC data (PF 1.53 scalp / ~1.2 swing across rounds).
    CHANNEL_PERIOD = 20
    STOP_ATR_MULT = 1.5
    TP_R = 2.0
