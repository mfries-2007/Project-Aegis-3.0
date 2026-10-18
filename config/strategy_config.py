"""
Strategy configuration layer.

Centralises which strategies are enabled per symbol, the minimum
confidence each strategy must clear, and the regime multipliers
applied by ``StrategyEngine``.

On top of the static config, the nightly learning memory can pause a
strategy: when its latest snapshot (data/learning/memory.json) lists a
strategy under "paused", that strategy stops generating live/paper
candidates until the evidence recovers. Backtests do not route through
``is_strategy_enabled`` and keep evaluating every strategy. Set
AEGIS_FORCE_ALL_STRATEGIES=1 to bypass the pause gate for research.
"""

import json
import os
from pathlib import Path

import learning.memory as memory_module
from learning.memory import load_memory


# 2026-09-20 evidence pass: Trend Following and ATR Squeeze retired
# (decision/strategy_gates.py verdicts); MACD Momentum (freqtrade port)
# and Donchian Breakout (turtle port) added as replacements.
# 2026-09-21: Squeeze Breakout (Bollinger compression port) and ADX
# Pullback (Wilder ADX continuation port) added as research candidates;
# the legacy roster is unchanged.
# 2026-09-25 verdict pass (fresh round, decision/strategy_gates.py):
# Pullback RETIRED (PF 0.47, WR 17.5%, n=57 — edge absent on sample;
# stays in the research tree, excluded from live candidates).
DEFAULT_ENABLED_STRATEGIES = [
    "MACD Momentum",
    "Donchian Breakout",
    "Squeeze Breakout",
    "ADX Pullback",
    "Breakout",
    "Range",
    "FVG",
    "Order Block",
    "CHOCH",
    "VWAP Reversion",
]

# 2026-10-02 round-8 verdict: Liquidity Sweep RETIRED from BTC and ETH
# (same standard as Pullback's 2026-09-25 retirement). Three rounds of
# evidence: BTC swing 0/5 twice, ETH swing 1/5, BTC scalp 0/1 —
# −19.65 cumulative with no green cell on either symbol. min_confidence
# entries are retained so a future repair round can re-enable it with
# fresh geometry without re-tuning from scratch.
RETIRED_STRATEGIES = [
    "Pullback",  # 2026-09-25: PF 0.47, WR 17.5%, n=57
    "Liquidity Sweep",  # 2026-10-02: −19.65 cumulative, zero green cells
]

# 2026-10-03 S-2a verdict: the four 09-29/30 reversion ports are HELD,
# NOT retired, and round 8's "structurally fee-blocked" row is
# SUPERSEDED — it was measured on code where these engines could not
# run at all.
#
# What round 8 recorded: zero trades. What it attributed them to: the
# fee wall (5m-ATR stops ~0.1% of price against a ~0.47% floor). What
# the round-8.1 autopsy actually found: the ports were registered here
# under PER-SYMBOL keys ("BTC RSI Reversion") while every gate lookup
# strips the prefix first (base_strategy_name), so is_strategy_enabled
# returned False for all four and they were dropped from every backtest
# leg and paper tick SINCE CREATION (round 8.1, bug 2). Two further
# bugs suppressed them on the paths that would have evaluated them: a
# hardcoded confidence-70 wall that voided the configured 62-65 floors
# (bug 3, 768 kills on RSI Reversion alone in a 20k probe), and the
# engine refusing geometry it had just produced — 801 of 1,207 scalp
# fires dying at the wall (bug 4).
#
# So "structurally fee-blocked, not signal-blocked" was a misattribution
# of a keying bug, and bug 4's clamp removed the stated cause outright.
# Neither KEEP nor RETIRE is supportable: evaluate_gates returns
# INSUFFICIENT_EVIDENCE at n=0 (MIN_SAMPLE_FOR_VERDICT = 20), and both
# prior retirements carried measured money (Pullback PF 0.47 n=57;
# Liquidity Sweep −19.65 cumulative). A retirement at n=0 would be a
# verdict invented after the fact, which is the one thing
# pre-registration exists to prevent.
#
# THE HOLD IS NOT SELF-CLEARING — this is the part that needs acting on.
# All four are mode_disabled on BOTH SCALP and SWING for BTC and ETH, so
# they cannot accumulate the evidence that would resolve the hold. A hold
# that cannot collect evidence is an indefinite retirement with better
# manners. Re-enabling SCALP for these four alone is the pre-registered
# first step. Their structural unlock is a filled maker rest (floor
# 0.4720% -> 0.3304% at p=1), NOT softer filters, and NOT a fee tier:
# 78.8% off is the threshold and no tier this account can evidence comes
# near it.
HELD_PENDING_MAKER_EVIDENCE = [
    "RSI Reversion",      # BTC 33/224, ETH 250/1534 signal fires
    "VWAP Band Scalp",    # BTC 29/224, ETH 165/1534
    "BB RSI Reversion",   # BTC  6/224, ETH  31/1534
    "Keltner Squeeze",    # BTC  1/224, ETH   7/1534
]


STRATEGY_CONFIG = {
    "BTCUSD": {
        # BTC RSI Reversion: SCALP-only until first verdict (n>=20) —
        # the archetype is a scalp engine; swing evidence would be
        # diluted by holds the 1R target never intended.
        "enabled": list(DEFAULT_ENABLED_STRATEGIES)
        + [
            # RESEARCH PORT KEY FIX (round-8 autopsy, 2026-10-02): these
            # are keyed by the SHARED base names, matching the gate
            # lookups (base_strategy_name strips the per-symbol prefix
            # before is_strategy_enabled / get_min_confidence /
            # get_regime_multiplier run). The previous per-symbol keys
            # ("BTC RSI Reversion") never matched any gate lookup, so
            # the four reversion ports were silently DROPPED from every
            # backtest leg and paper tick — zero trades was a keying
            # bug, not weak signals.
            #
            # 2026-10-14: RSI Reversion was MISSING from this list. That
            # key fix deleted the prefixed name and re-added three of
            # the four base names, so the fourth stayed invisible on
            # BTCUSD while ETHUSD carried all four — the same class of
            # bug it was written to close, one name narrower. The S-2a
            # verdict needs BOTH symbols to reach the n>=20 a verdict
            # requires, and BTCUSD was the symbol where that was
            # structurally impossible.
            #
            # SCALP-only by design, and this list does not decide that:
            # the port is added here so the SCALP gate admits it, while
            # mode_disabled.SWING below keeps refusing it on SWING.
            # tests/test_reversion_cohort_verdict.py pins both
            # directions.
            "RSI Reversion",
            "VWAP Band Scalp",
            "BB RSI Reversion",
            "Keltner Squeeze",
        ],
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            # RSI Reversion (2026-09-29): Connors-style scalp reversion.
            # High-frequency archetype — score caps at 86 by design, so
            # the floor sits below trend strategies' floors on purpose.
            # First verdict needs n>=20 (round 7+); floor 64 keeps the
            # capitulation-scored entries while dropping bare extremes.
            "RSI Reversion": 64,
            "VWAP Band Scalp": 62,
            "BB RSI Reversion": 62,
            "Keltner Squeeze": 65,
        },
        # Round-5 verdict (2026-09-29): MACD Momentum PF 0.58 n=35 on
        # SWING (RETIRE per pre-registered gate) while PF 1.36 n=28 on
        # SCALP (PASS). First mode-scoped retirement: the mode flag
        # below lets MACD keep collecting scalp evidence.
        #
        # ROUND-7 OVERTURN (2026-10-02): the round-5 scalp PASS did not
        # survive a 100x larger sample. On 136,307 BTCUSD SCALP candles
        # MACD Momentum printed n=135, WR 28.1%, PF 0.816, pnl -16.33 -
        # 79% of every trade the leg took, and the single reason the leg
        # finished at net -9.63. Round 5's n=28 PF 1.36 was noise.
        #
        # MACD is therefore retired on BOTH modes: the round-5 scalp
        # pass is what kept a losing strategy in the live roster, and
        # SCALP as a whole is now disabled below, so keeping it "enabled
        # for scalp" bought nothing but the loss.
        "mode_disabled": {
            "SCALP": [
                # Round-7 (2026-10-02): SCALP is suspended on BTC
                # outright. Every scalp leg is negative on current code
                # (BTC SCALP net -9.63 PF 0.911; ETH SCALP net -1.11 PF
                # 0.976) and the round-7 record shows the loss is not a
                # single bad strategy - BTC Donchian PF 1.337 and ADX
                # Pullback PF 2.312 both PROFITED inside the same losing
                # leg. The mode is disabled as a unit, and can be
                # re-enabled per strategy once a scalp leg proves
                # positive over a full archive.
                "MACD Momentum",
                "Donchian Breakout",
                "Squeeze Breakout",
                "ADX Pullback",
                "Breakout",
                "Range",
                "FVG",
                "Order Block",
                "CHOCH",
                # P3 RE-ENABLE (this session): RSI Reversion and VWAP Reversion
                # are now LIVE for BTC SCALP. Both were in the suspend list; both
                # removed here so the live BTC SCALP roster gains two scalp entries.
                # This is SCOPED to BTC SCALP only; ETH/XRP/etc. configs untouched.
                # P0 SUSPEND (2026-10-02): the four 09-29/30 reversion
                # ports were left running here, so "SCALP is suspended"
                # was only true for 9 of 13 strategies and the mode was
                # never actually off. They are added now because the
                # operator's rule is the unit, not the strategy: suspend
                # scalping entirely until a scalp leg proves positive.
                # Cost of closing this is ~zero either way — round 8
                # measured all four at ZERO trades. So this changes the
                # roster, not the baseline number.
                #
                # CORRECTION (2026-10-03, S-2a): the round-8 comment here
                # blamed that zero on the fee wall. It was the keying bug
                # (round 8.1 bug 2) — these engines were never evaluated.
                # The attribution is withdrawn; see
                # HELD_PENDING_MAKER_EVIDENCE above for the verdict and
                # the evidence still owed before it can be settled.
                #
                # S-2a RE-ENABLE (2026-10-03): the four ports are REMOVED
                # from this SCALP list, deliberately and scoped to them
                # alone. The round-7 unit suspension still stands for the
                # other nine — that decision is unchanged and untouched.
                #
                # WHY: the hold could not collect its own evidence. All
                # four were mode_disabled on BOTH modes, so they could
                # never reach the n>=20 that any verdict requires, which
                # makes a "hold" indistinguishable from a retirement done
                # quietly. Measured on the BTCUSD archive
                # (tools/reversion_port_fee_check.py): all four emit stops
                # of 0.027-0.067% against a 0.472% floor, and the round-8.1
                # stop clamp now widens them to the floor, so an enabled
                # port TRADES rather than being refused. The trade is
                # feasible; whether it wins is the open question.
                #
                # This buys EVIDENCE, not P&L. These four are expected to
                # lose money at floor geometry — that is the measurement.
                # They are re-enabled to find out, and the pre-registered
                # gates (n>=20, PF/WR/avgR) decide the verdict after.
                #
                # SWING stays off for all four: they are scalp-only by
                # design (1R targets on 5m-ATR stops), and the round-7
                # swing evidence on VWAP Reversion was a 95% regime-gate
                # kill rate. A swing leg would not test them honestly.
            ],
            "SWING": [
                "MACD Momentum",
                "RSI Reversion",
                "VWAP Band Scalp",
                "BB RSI Reversion",
                "Keltner Squeeze",
                # VWAP Reversion (2026-10-02, P1 measured): 249
                # attempts on BTC SWING, 13 survived, 236 killed by the
                # regime gate — a 95% kill rate, and 61% of EVERY
                # regime-gate kill on the symbol. It is a
                # mean-reversion engine sitting in a trending roster;
                # the gate's verdict is correct, the roster entry is
                # wrong. The four reversion ports above were disabled
                # for the same reason and this one was simply missed.
                # min_confidence is retained so a re-enable needs no
                # re-tuning.
                "VWAP Reversion",
            ],
        },
    },
    "ETHUSD": {
        # 2026-09-27 verdict (overnight round, data/backtests/*_latest.json):
        # the 09-26 repair FAILED its pre-registered rule — MACD n=24 PF
        # 0.3358 and Donchian n=54 PF 0.5346 still bleed above n>15 even
        # at the raised floors (78/80), while ETH's own edge sits in
        # ADX Pullback (PF 1.94 scalp / 2.09 swing) and Squeeze Breakout
        # (4.59). Both are DISABLED on ETH; the retained min_confidence
        # entries below keep their tuning for a future re-enable.
        "enabled": [
            "Squeeze Breakout",
            "ADX Pullback",
            "Breakout",
            "Range",
            "FVG",
            "Order Block",
            "CHOCH",
            "VWAP Reversion",
            # ETH RSI Reversion (2026-09-29): the profit lever — ETH
            # overshot-then-snapped every structure stop-out in round 5,
            # so a fast reversion engine monetizes exactly that motion.
            "RSI Reversion",
            # 09-30 research ports: SCALP-only until first verdict.
            "VWAP Band Scalp",
            "BB RSI Reversion",
            "Keltner Squeeze",
        ],
        # Round-5 scalp verdict (2026-09-29): OB + LS went 0-for-13 on
        # ETH scalp, avgR = -1.00 — every trade hit its full stop.
        # Round-6 verdict (2026-09-30): OB swing printed its SECOND
        # consecutive sub-0.7 PF (0.83 -> 0.57, 0-for-7) — the repair
        # round it was granted confirmed the structural loss. Disabled
        # on SWING too; LS swing stays (n=4, still evidence-only).
        # ETH RSI Reversion: SCALP-only until first verdict, same rule
        # as the BTC mould.
        # ROUND-7 (2026-10-02): ETH SCALP is suspended outright, same
        # evidence as BTC - the leg finished net -1.11 at PF 0.976, with
        # ADX Pullback (n=46, PF 0.915) the dominant drag. Previously
        # only Order Block and Liquidity Sweep were mode-disabled here,
        # so the losing strategies kept trading.
        "mode_disabled": {
            "SCALP": [
                "Order Block",
                "Liquidity Sweep",
                "MACD Momentum",
                "Donchian Breakout",
                "Squeeze Breakout",
                "ADX Pullback",
                "Breakout",
                "Range",
                "FVG",
                "CHOCH",
                "VWAP Reversion",
                # P0 SUSPEND (2026-10-02): same closure as BTC — ETH's
                # scalp list was also missing the four reversion ports,
                # so ETH SCALP was never fully off either. ETH SCALP is
                # net -1.11 PF 0.976.
                #
                # CORRECTION (2026-10-03, S-2a): the "fee-blocked to zero
                # trades" clause repeated round 8's superseded
                # attribution — the keying bug meant these engines were
                # never evaluated at all.
                #
                # S-2a RE-ENABLE (2026-10-03): the four ports are REMOVED
                # from this SCALP list, same scoped change as BTC. The
                # round-7 suspension of the other eleven stands. ETH is
                # where these engines were expected to work best — the
                # research pass recorded the highest signal-layer fire
                # counts here (RSI(2) 250/1534, VWAP Band 165/1534) — so
                # ETH SCALP is the more informative of the two legs and
                # the one to read first. This buys EVIDENCE, not P&L.
                #
                # SWING stays off: scalp-only by design, 1R targets on
                # 5m-ATR stops. See BTCUSD mode_disabled for the full
                # reasoning and the measurement behind the re-enable.
            ],
            "SWING": [
                "RSI Reversion",
                "Order Block",
                "VWAP Band Scalp",
                "BB RSI Reversion",
                "Keltner Squeeze",
                # VWAP Reversion (2026-10-02, P1 measured): 262
                # attempts on ETH SWING, 10 survived, 252 killed by the
                # regime gate — 96% kill rate, 59% of every regime-gate
                # kill on the symbol. Same finding as BTC: correct
                # verdict from the gate, wrong entry in the roster.
                "VWAP Reversion",
            ],
        },
        "min_confidence": {
            "MACD Momentum": 78,
            "Donchian Breakout": 80,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
            "RSI Reversion": 62,
            "VWAP Band Scalp": 62,
            "BB RSI Reversion": 62,
            "Keltner Squeeze": 65,
        },
        # Mould params removed with the 09-27 disable (the 09-26 mould
        # — MACD STOP_ATR 1.6/TP_R 2.5, Donchian CHANNEL_PERIOD 34/
        # STOP 2.0/TP 2.5 — did not save the cells; restore alongside
        # the min_confidence entries if either strategy re-enables).
    },
    # 2026-09-26: SOL/DOGE start with the BTC/ETH roster verbatim —
    # per-symbol evidence cells (strategy|regime|SYMBOL) accumulate from
    # round one, and the first verdict pass will set their own thresholds.
    "SOLUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        # ROUND-9 RETIREMENT (2026-10-03): Donchian Breakout off SOL,
        # BOTH modes. This is the only strategy/symbol pair in the
        # eight-leg round that loses on a large sample in one mode and
        # keeps losing in the other, while the SAME strategy is green
        # on the other three symbols:
        #
        #   symbol  mode    n    PF      net
        #   BTCUSD  SCALP   32   1.3368   +5.69
        #   BTCUSD  SWING   39   1.2829   +5.92
        #   DOGEUSD SCALP   44   1.1714   +2.55
        #   DOGEUSD SWING   32   1.3191   +3.72
        #   SOLUSD  SCALP   40   0.6955  -10.72
        #   SOLUSD  SWING   33   0.6237  -13.01
        #
        # n=73 across the two SOL cells, -23.72 net, and the two PF
        # values agree with each other, so this is a level shift on the
        # symbol rather than one unlucky stretch. Per-symbol
        # retirement is the right instrument: a global retirement would
        # also delete the four profitable cells above, and the round-5
        # MACD precedent (PF 0.58 on BTC swing while PASSING on BTC
        # scalp) is the same shape.
        #
        # NOT retired: SOL MACD Momentum (SCALP PF 1.686 n=41, SWING
        # PF 2.110 n=19) and SOL Order Block. Those stay under
        # evaluation.
        "mode_disabled": {
            "SCALP": ["Donchian Breakout"],
            "SWING": ["Donchian Breakout"],
        },
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
        },
    },
    "DOGEUSD": {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        # 2026-10-11 ROUND-10 RETIREMENT: MACD Momentum and Order Block off
        # DOGE, BOTH modes. Measured on the 2026-10-11 engine exports
        # (data/backtests/DOGEUSD_{SWING,SCALP}_latest.json):
        #
        #   strategy        SWING                          SCALP
        #   MACD Momentum    n=29 PF 0.621 net -3.812      n=37 PF 0.665 net -5.044
        #   Order Block      n=58 PF 0.644 net -6.837      n=34 PF 0.793 net -2.517
        #
        # n=66 and n=92 combined, PF below 1.0 in BOTH modes for both, and
        # the sign never flips. Each clears MIN_SAMPLE_FOR_VERDICT (20) in
        # each mode SEPARATELY -- the bar the SOL Donchian retirement met
        # (n=73, PF 0.62-0.70, same two-mode agreement).
        #
        # They are also the entire loss. DOGE SWING's gross PnL is -0.851
        # against a 7.325 fee bill, so fees are 90% of the damage; these
        # two contribute -5.323 of that gross AND pay 5.297 of those fees.
        # The three strategies that traded and were gross-positive
        # (Donchian, ADX Pullback, FVG) are +4.472 gross / +2.444 net.
        # Removing these two takes SWING -8.172 -> +2.444 (n=51) and
        # SCALP -5.182 -> +2.378 (n=52).
        #
        # ROSTER SURGERY, NOT PARAMETER TIGHTENING: the 2026-10-09 XRP
        # Momentum note already established that raising min_confidence on
        # a losing signal "only shrinks the sample without improving it" --
        # its winning and losing trades carry overlapping confidence.
        #
        # CAVEAT that travels with this: those post-cut figures are
        # in-sample (the losers were identified on the same window that
        # shows them losing). The two-mode agreement is what lifts it above
        # pure curve-fitting. Re-run both legs and read the new
        # expectancy_ci before allocating capital -- docs/DOGE_ENGINE_
        # VERDICT_AND_CORPUS_REBUILD_2026_10_11.md step 2.
        #
        # `enabled` and `min_confidence` keep both entries so a future
        # repair round can re-enable them with fresh geometry without
        # re-tuning from scratch (same pattern as RETIRED_STRATEGIES).
        # 2026-10-12 (funding-push iteration 3): an ADX Pullback
        # retirement on SCALP was proposed from the joint export (ADX
        # Pullback -7.1058 over 75 trades inside a +15.71 cell) and
        # REVERTED UNMEASURED. The sibling XRP change, tested the same
        # day, made its cell WORSE (-1.26 -> -8.33): removing one
        # strategy changes the trades the others take, so a joint-run
        # per-strategy split is not a prediction. This one is queued for
        # its own re-run rather than carried on faith -- see
        # docs/XRP_DOGE_FUNDING_LOG.md section 5 note 6.
        "mode_disabled": {
            "SCALP": ["MACD Momentum", "Order Block"],
            "SWING": ["MACD Momentum", "Order Block"],
        },
        "min_confidence": {
            "MACD Momentum": 70,
            "Donchian Breakout": 75,
            "Squeeze Breakout": 75,
            "ADX Pullback": 70,
            "Breakout": 75,
            "Range": 72,
            "Liquidity Sweep": 70,
            "FVG": 75,
            "Order Block": 70,
            "CHOCH": 70,
            "VWAP Reversion": 70,
        },
    },
    # 2026-10-07: XRPUSD added to the config layer so the per-symbol
    # registry classes (strategy/xrp/*.py) can actually fire. Without this
    # entry get_symbol_config() falls back to the roster for the enabled
    # list and an empty min_confidence dict (defaulting every floor to 70),
    # and base_strategy_name() did not strip the "XRP " prefix (fix in
    # strategy/registry.py) so every gate lookup failed. The enabled list
    # matches the registry's SYMBOL_STRATEGY_CLASSES for XRPUSD: the 7
    # roster strategies plus XRPOrderBlock (which has XRP-specific sizing
    # rails but shares the OrderBlockStrategy detection/confidence logic).
    # No evidence exists yet for any XRP strategy, so floors match the
    # DOGEUSD no-evidence template and no mode-scoped retirements apply.
    "XRPUSD": {
        "enabled": [
            "Order Block",
            "Momentum",
            # 2026-10-10: the measured Donchian port (strategy/xrp/donchian.py,
            # channel 34 from tools/donchian_range_scan, gate = the risk
            # layer's 0.472% wall). Keyed by the SHARED base name — the
            # gate lookups strip the "XRP " prefix (round-8 autopsy).
            # Enabled so the engine legs can produce a verdict; the
            # signed-off evidence gate retires it (mode_disabled, or the
            # nightly pause gate) if those legs do not earn it.
            "Donchian Breakout",
        ],
        "min_confidence": {
            "Order Block": 70,
            "Momentum": 75,
            # Same floor the roster gives Donchian on BTC/ETH/DOGE (75).
            # Its scoring bands top out at 85 (aligned + ADX>=30), so 75
            # is reachable but demands real confluence.
            "Donchian Breakout": 75,
        },
    "mode_disabled": {
        "SCALP": [
            "Breakout",
            "FVG",
            "ADX Pullback",
            "CHOCH",
            "VWAP Reversion",
            "MACD Momentum",
            "Range",
            # 2026-10-09, measured on the 30d/1m XRP run: XRP Momentum on
            # SCALP is NET NEGATIVE — 39 trades, 28.2% win rate, gross
            # long PnL -8.73, vs XRP Order Block's +15.14 on the same
            # window. The SIGNAL is the problem, not the gate: Momentum's
            # winning and losing trades carry overlapping confidence
            # (75-87), so raising min_confidence only shrinks the sample
            # without improving it. It stays ON for SWING, where its long
            # side made +14.58 on the same dataset. Re-enable on SCALP
            # only with a designed variant and its own walk-forward.
            "Momentum",
            # 2026-10-12 (funding-push iteration 3): Donchian Breakout was
            # retired here and then REVERTED the same day, because the
            # re-run measured the change and it FAILED.
            #
            # The reasoning that produced it looked sound: on the joint
            # export Order Block read +2.4786 net (36 trades) against
            # Donchian's -3.6879 (10 trades), so Donchian looked like the
            # cell's entire drag. With Donchian disabled the re-run
            # measured:
            #
            #   XRP Order Block  36 trades  WR 27.78%  PF 0.8689  net -8.3321
            #   P(expectancy <= 0) = 0.6598
            #
            # i.e. the surviving strategy got WORSE than the cell it was
            # supposed to rescue (-1.26 -> -8.33). Per-strategy
            # attribution taken from a JOINT run does not predict what a
            # strategy does alone -- the strategies share the engine's
            # decision path, so removing one changes the trades the other
            # takes. Reverted; the lesson is recorded in
            # docs/XRP_DOGE_FUNDING_LOG.md section 5 note 6.
        ],
        # XRP Order Block and XRP Momentum are deliberately NOT disabled
        # on SWING: the operator wants both modes running side by side on
        # the same dataset so each can contribute. In SWING their signal
        # fires but their structural levels are ignored (they are not on
        # SWING_STRUCTURAL_STRATEGIES), so the mode's own wider geometry
        # governs -- which is the behaviour every non-allowlisted
        # strategy gets, and the only evidence-backed swing shape here.
        "SWING": [
            "Breakout",
            "FVG",
            "ADX Pullback",
            "CHOCH",
            "VWAP Reversion",
            "MACD Momentum",
            "Range",
        ],
    },
    },
}


REGIME_MULTIPLIERS = {
    "TRANSITION": {
        # 2026-09-18 (evening), evidence-based refinement of the uniform
        # 0.90 dampener: the BTC scalp backtest's 8 losses split
        # TREND-type strategies (7 losses, worst avg R) from mean-
        # reversion/structure types that hunt exactly the fading and
        # compression states TRANSITION contains. VWAP Reversion and
        # ATR Squeeze are new with no evidence either way — neutral 1.0
        # until their own trades exist.
        "MACD Momentum": 1.00,
        "Donchian Breakout": 1.00,
        "Squeeze Breakout": 0.85,
        "ADX Pullback": 0.90,
        "Pullback": 0.90,
        "Order Block": 0.90,
        "CHOCH": 0.90,
        "Breakout": 0.85,
        "Range": 0.95,
        "Liquidity Sweep": 0.95,
        "FVG": 1.00,
        "VWAP Reversion": 1.00,
    },
    "TRENDING_BULL": {
        "MACD Momentum": 1.10,
        "Donchian Breakout": 1.08,
        "Squeeze Breakout": 1.04,
        "ADX Pullback": 1.08,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
        "VWAP Reversion": 0.85,
    },
    "TRENDING_BEAR": {
        "MACD Momentum": 1.10,
        "Donchian Breakout": 1.08,
        "Squeeze Breakout": 1.04,
        "ADX Pullback": 1.08,
        "Pullback": 1.08,
        "Order Block": 1.06,
        "CHOCH": 1.05,
        "Breakout": 1.04,
        "Range": 0.85,
        "Liquidity Sweep": 0.92,
        "FVG": 1.00,
    },
    "RANGING": {
        "Range": 1.10,
        "Liquidity Sweep": 1.08,
        "FVG": 1.04,
        "Breakout": 0.95,
        "MACD Momentum": 0.85,
        "Squeeze Breakout": 0.95,
        "ADX Pullback": 0.90,
        "Pullback": 0.90,
        "Order Block": 1.00,
        "CHOCH": 1.00,
        "VWAP Reversion": 1.08,
        "Donchian Breakout": 1.00,
        # RSI Reversion (2026-09-29): reversion IS the ranging regime's
        # native strategy — the boost mirrors Range's. VOLATILE maps to
        # TRANSITION in the analysis layer, where the 1.00 default is
        # neutral-until-evidence, matching the shared strategy's stance.
        "RSI Reversion": 1.10,
        # 09-30 reversion ports: same ranging-native boost as RSI
        # Reversion / Range — the engines only fire in RANGING/VOLATILE
        # anyway; the multiplier keeps their scored confidence in band.
        "VWAP Band Scalp": 1.10,
        "BB RSI Reversion": 1.10,
    },
}


def normalize_symbol(symbol):
    """Uppercase a symbol label, tolerating ``None``."""

    if not symbol:
        return None
    return str(symbol).strip().upper()


def get_symbol_config(symbol):
    """Return the configuration block for ``symbol``."""

    normalized = normalize_symbol(symbol)

    if normalized and normalized in STRATEGY_CONFIG:
        return STRATEGY_CONFIG[normalized]

    if normalized in _symbol_rosters():
        return {
            "enabled": list(_symbol_rosters()[normalized]),
            "min_confidence": {},
        }

    return {
        "enabled": list(DEFAULT_ENABLED_STRATEGIES),
        "min_confidence": {},
    }


def get_symbol_params(symbol):
    """Per-symbol strategy parameter overrides ("moulding").

    Returns {strategy_name: {param_name: value}}. A strategy whose name
    is absent trades its defaults. Values override class attributes of
    the strategy instance (see StrategyEngine.apply_params), so tuning
    a strategy for one symbol never forks the strategy code.
    """

    return get_symbol_config(symbol).get("params", {})


FORCE_ALL_STRATEGIES_ENV = "AEGIS_FORCE_ALL_STRATEGIES"


_pause_cache = {"key": None, "paused": set()}


def _paused_strategies():
    """Strategies paused by the latest nightly memory snapshot.

    mtime-cached: the paused set only changes when the nightly job
    rewrites memory.json, but this gate runs once per strategy per
    candle — uncached, that was ~23k disk reads in a single backtest
    (profiled 13s of a 146s run). The path is resolved through the
    learning.memory module so test monkeypatching keeps working.
    """

    path = memory_module.MEMORY_PATH
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        _pause_cache["key"] = None
        _pause_cache["paused"] = set()
        return set()

    if _pause_cache["key"] == key:
        return _pause_cache["paused"]

    snapshots = load_memory()
    paused = set(snapshots[-1].get("paused") or []) if snapshots else set()
    _pause_cache["key"] = key
    _pause_cache["paused"] = paused
    return paused


def is_strategy_enabled(symbol, strategy_name, trade_mode=None, paused=None):
    """Return True when ``strategy_name`` may trade ``symbol``.

    A strategy must pass both the static per-symbol config and the
    nightly memory's evidence-based pause gate. The force environment
    variable bypasses only the pause gate (never the static config).

    ``trade_mode`` (SCALP/SWING) enables MODE-SCOPED retirements: round-5
    evidence (2026-09-29) showed MACD Momentum PF 0.58 on BTC swing while
    PASSING on BTC scalp (PF 1.36) — a per-symbol flag cannot express
    that, a per-mode one can.

    ``paused`` lets a caller that loops over many strategies pass the
    pause set it already resolved, so the mtime check inside
    _paused_strategies() runs ONCE per sweep instead of once per
    strategy. Profile (2026-10-02): a 3000-candle backtest slice made
    21,986 filesystem stats — ~7 per candle, each ~0.17 ms under
    Windows Defender — because the gate re-stated memory.json for every
    strategy on every bar. Within one sweep the 13 reads are
    nanoseconds apart and the mtime cache already returns the same
    value, so hoisting the read is behaviour-preserving. Omit the
    argument and the gate behaves exactly as before.
    """

    config = get_symbol_config(symbol)
    enabled = config.get("enabled", [])

    if enabled and strategy_name not in enabled:
        return False

    mode_scoped = config.get("mode_disabled", {}).get(
        str(trade_mode or "").strip().upper(), []
    )
    if strategy_name in mode_scoped:
        return False

    force = os.environ.get(FORCE_ALL_STRATEGIES_ENV, "").strip().lower()
    if force not in ("", "0", "false"):
        return True

    return strategy_name not in (
        _paused_strategies() if paused is None else paused
    )


def _symbol_rosters():
    """Lazily resolved per-symbol rosters.

    Imported inside the function: strategy/__init__ pulls the engine,
    which imports this module — a module-level import would cycle.
    After the first call the lookup is a sys.modules hit.
    """
    from strategy.rosters import SYMBOL_ROSTERS

    return SYMBOL_ROSTERS


def enabled_roster(symbol):
    """The strategy names configured for ``symbol`` (display order).

    One owner for "which strategies does THIS symbol use" — sourced
    from the symbol's strategy package (strategy/btc, strategy/eth —
    see strategy/rosters.SYMBOL_ROSTERS), falling back to the default
    roster for symbols without their own package. The GUI's
    strategy-efficiency table lists exactly this roster for the
    selected symbol instead of whatever strategies happen to have
    closed trades in the store.
    """
    normalized = normalize_symbol(symbol)
    rosters = _symbol_rosters()
    if normalized in rosters:
        return list(rosters[normalized])
    config = get_symbol_config(symbol)
    return list(config.get("enabled") or DEFAULT_ENABLED_STRATEGIES)


def get_min_confidence(symbol, strategy_name, default=70):
    """Return the configured confidence threshold for a strategy."""

    config = get_symbol_config(symbol)
    thresholds = config.get("min_confidence", {})

    return thresholds.get(strategy_name, default)


def get_regime_multiplier(regime, strategy_name):
    """Return the regime-adaptive weight for a strategy."""

    regime = str(regime or "").strip().upper()

    # Vocabulary aliases: "RANGE" (legacy) and "CONSOLIDATION"
    # (decision/market_state.py's label for the ranging state) both
    # mean the same market state as "RANGING".
    if regime in ("RANGE", "CONSOLIDATION"):
        regime = "RANGING"

    table = REGIME_MULTIPLIERS.get(regime, {})

    return table.get(strategy_name, 1.0)