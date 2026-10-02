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
    # Round-7 pre-registration (2026-09-29): TP 2.0R -> 2.5R for the
    # swing fine-tune the operator asked for. Donchian wins pay +2.5R
    # average (round-5 BTC swing: 13/30 TP exits, avgWin 1.49 vs avgLoss
    # 0.88) — letting winners run one more half-R is the lowest-risk
    # lever on the roster's most reliable cell. Revert if round-7 PF
    # drops below 1.2 on swing. ROUND 8 (2026-10-02): trigger FIRED —
    # swing PF 1.10 on n=18 (round-6 geometry did PF 1.66 +11.98).
    # Reverting to TP 2.0R.
    CHANNEL_PERIOD = 20
    STOP_ATR_MULT = 1.5
    TP_R = 2.0
