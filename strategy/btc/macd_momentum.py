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
    #
    # 2026-10-02 REPAIR TUNE — the ONLY strategy this round's
    # pre-registered gates failed (n=135, PF 0.82, REPAIR band).
    # Everything else on the roster is either KEEP or below the
    # 20-trade sample floor and was deliberately left alone.
    #
    # DIAGNOSIS: the signal is not the problem. Gross PnL over those
    # 135 trades was +7.14 while fees were 23.47 — net −16.33. The stop
    # was sitting at exactly 0.480% of price, which is
    # scalp_geometry.MIN_VIABLE_STOP_FRACTION, the fee-wall floor. At
    # that width the round-trip fee is 0.414R of risk per trade against
    # a gross edge of only 0.126R, so the edge could never survive its
    # own costs.
    #
    # EVIDENCE: backtesting/geometry_sweep.py replaying all 135 trades
    # forward against the real 1m archive. The positive region is a
    # PLATEAU, not a spike — 1.00–1.25% stop x 1.0–1.5R all score
    # +0.03..+0.07R — which is what a real effect looks like rather
    # than a curve-fit. At the previous 0.50% stop EVERY target is
    # negative (−0.12..−0.23R). Chosen 3.0 / 1.25 sits inside that
    # plateau on the higher-resolution corner.
    #
    # HONEST LIMIT — THIS IS IN-SAMPLE. The sweep optimised on the same
    # 135 trades this judgement came from. It is a hypothesis, not a
    # validated setting: the next round is the test, and per
    # docs/REAL_MONEY_READINESS.md it must clear the same gates on fresh
    # data before any trust. Do not read this as "MACD is fixed".
    #
    # 1.4 -> 3.0 ATR: the median realised stop was 0.480% at 1.4 ATR
    # (implied ATR ~0.343%), so 3.0 ATR targets ~1.03%.
    #
    # ------------------------------------------------------------------
    # BLOCKED 2026-10-02 — the tune above was measured, applied, and
    # then ROLLED BACK because it turned out to be INERT.
    #
    # Verified empirically: a 6,000-candle BTC scalp slice after the
    # change still produced stop=0.480% and TP_R=3.00 in the ledger —
    # i.e. exactly scalp_geometry's clamped output, not this file's
    # numbers. The strategy's structural levels are being overridden
    # before they reach the position, so editing STOP_ATR_MULT/TP_R
    # here changes nothing.
    #
    # Shipping a parameter change that provably does not alter
    # behaviour would be a landmine: it would sit in the file looking
    # like a repair while doing nothing. Values are left at the
    # originals until the seam is fixed, and the diagnosis above is
    # kept because it is sound and independent of the plumbing.
    #
    # THE REAL BLOCKER: deciding whether a strategy may own SCALP
    # geometry is a cross-cutting seam question, not a BTC-MACD one.
    # Round 8 already found that honouring strategy stops on SWING
    # collapsed BTC swing Donchian from 34 trades to 7, and widened
    # that seam for SCALP precisely to unblock the reversion ports.
    # Changing it again to suit one strategy would move every scalp
    # strategy at once, on one symbol's evidence. That is an operator
    # decision, recorded in docs/current_task.md, not a tuning call.
    STOP_ATR_MULT = 1.4
    # 3.0R was the engine's scalp default, not this strategy's 2.0 —
    # and it is the wrong shape for this signal. The plateau peaks at
    # 1.0-1.5R. Blocked above for the same reason.
    TP_R = 2.0
