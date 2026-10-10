"""
Professional Decision Engine
"""

import contextlib
import os
import strategy
import time
from strategy.strategy_engine import StrategyEngine
from decision.debug_gate import debug_enabled, maybe_print
from decision import confidence_ai
from decision.signal_memory import SignalMemory
from decision.risk.position_size import PositionSize
from decision.risk.account_projection import AccountProjection

from decision.ai_score import AIScore
from decision.confluence_engine import ConfluenceEngine
from decision.dynamic_confidence import DynamicConfidence
from decision.probability import ProbabilityEngine
from decision.trade_quality import TradeQuality
from decision.market_bias import MarketBias
from decision.market_state import MarketState
from decision.signal_history import SignalHistory
from decision.trade_filter import TradeFilter

from decision.execution.position_evaluator import PositionEvaluator
from decision.execution.action_engine import ActionEngine
from decision.execution.entry_quality import EntryQuality
from decision.execution.exit_engine import ExitEngine
from decision.execution.volume_confirmation import VolumeConfirmation
from decision.execution.multi_timeframe_engine import MultiTimeframeEngine
from decision.execution.entry_trigger import EntryTrigger
from decision.execution.trade_manager import TradeManager
from decision.execution.dynamic_leverage import DynamicLeverage
from decision.execution.multi_target import MultiTarget
from decision.execution.trailing_stop import TrailingStop
from decision.execution.break_even import BreakEven
from decision.risk.adaptive_trailing import trail_take_profit
from decision.execution.partial_exit import PartialExit

from decision.lifecycle.trade_lifecycle import TradeLifecycle
from decision.statistics.trade_statistics import TradeStatistics
from decision.journal.trade_journal import TradeJournal

from decision.trade_candidate import TradeCandidateEngine

from decision.risk.market_risk import RiskScore
from decision.risk.portfolio_risk import PortfolioRisk
from decision.risk.performance_risk import PerformanceRisk
from decision.risk.execution_risk import ExecutionRisk
from decision.risk.final_risk import FinalRisk

from decision.risk.adaptive_stop import adaptive_stop_loss
from decision.risk.adaptive_target import adaptive_take_profit
from decision.risk.risk_reward import risk_reward
from decision.risk.scalp_geometry import scalp_levels
from decision.risk.maker_entry import decide as maker_entry_decide
from decision.risk.swing_geometry import swing_levels
from decision.risk.fee_wall import clears_fee_wall, min_stop_fraction
from decision import collection_mode as _collection
from decision import research_hook as _research_hook
from config.strategy_config import get_min_confidence
from decision.collection_mode import collection_confidence_floor
from strategy.registry import base_strategy_name
from collections import Counter

# Decision funnel (round-8 autopsy, 2026-10-02): "why no trades" needs
# numbers, not vibes. decide() counts every gate crossing here; a bench
# or backtest run prints decision_engine.funnel_report() and you see
# exactly which gate kills the candidates.
FUNNEL = Counter()


def funnel_report():
    """Snapshot of the funnel counters (and a reset, for isolation)."""
    snapshot = dict(FUNNEL)
    FUNNEL.clear()
    return snapshot


def funnel_snapshot():
    """Cumulative counters WITHOUT clearing.

    funnel_report() resets on read, which is right for a backtest
    (each run isolated) and wrong for a live GUI panel: a panel
    refreshing every few seconds would zero the evidence it just read
    and always show near-empty numbers. The terminal reads this
    cumulative view; the backtest launchers keep using the clearing
    one. Consumers that want per-tick deltas subtract their own
    previous snapshot.
    """
    return dict(FUNNEL)


def funnel_delta(previous, current):
    """Per-tick deltas between two cumulative snapshots.

    Counter keys are never removed by the pipeline, but a new key can
    appear, so union both sides and floor at zero rather than assuming
    the key sets match.
    """
    keys = set(previous or {}) | set(current or {})
    return {
        key: max(0, int(current.get(key, 0)) - int(previous.get(key, 0)))
        for key in keys
    }


@contextlib.contextmanager
def funnel_isolation():
    """Scope the module-global FUNNEL so a diagnostic reads only its own ticks.

    FUNNEL is a process-wide Counter that a backtest or live autopilot
    may also be accumulating into. A diagnostic that wants per-tick
    funnel deltas (tools/execution_ready_diagnosis) has to subtract a
    snapshot from the running total, which is exactly what an isolation
    scope makes unnecessary: take a clean baseline on enter, clear the
    live counter, yield it, and restore the baseline plus whatever this
    scope accumulated on exit. Mirrors source_lock.engine_lock: acquire
    the shared resource, do the work, restore the prior state.
    """
    baseline = dict(FUNNEL)
    FUNNEL.clear()
    try:
        yield FUNNEL
    finally:
        # FUNNEL now holds ONLY what this scope accumulated (it started
        # cleared), so fold those counts back onto the baseline by SUM —
        # not update(), which would overwrite a baseline value the scope
        # also touched and silently lose the pre-scope total.
        for key, value in FUNNEL.items():
            baseline[key] = baseline.get(key, 0) + int(value)
        FUNNEL.clear()
        FUNNEL.update(baseline)

# Swing-structural allowlist (round-8 autopsy, 2026-10-02): strategies
# whose own geometry is VALIDATED for swing and may therefore override
# the swing defaults. ETH ADX Pullback's ATR-scaled geometry is the
# only member — it printed PF 1.34/1.38 in round 8 under exactly these
# levels. Everything else on swing uses the mode geometry that earned
# round 6's evidence (Donchian wide stops, PF 1.66, 34 trades).
SWING_STRUCTURAL_STRATEGIES = {
    "ETH ADX Pullback",
}


# -------------------------------------------------
# Maker-aware fee floor (2026-10-03)
# -------------------------------------------------
#
# The fee wall prices a taker/taker round trip. A post-only entry is a
# maker fill 60% of the time per side, which would move the stop floor
# from 0.472% to 0.330% of price and admit tighter geometry.
#
# It is OFF unless an operator has set a measured fill probability,
# because the floor is a CLAIM about fills, not an arithmetic fact:
# under take-if-crossed a rest that gets crossed is cancelled and
# taken at TAKER, so admitting geometry on a p=1.0 maker floor admits
# trades that can pay 0.357 of risk in fees against a 0.25 budget --
# the wall silently inverted. The expected round trip is priced at the
# stated p instead, which degrades to the taker floor at p=0.
#
# Backtests are excluded on purpose: the backtest engine already owns
# the fill decision per trade (backtesting/cost_model.py), and letting
# the decision layer widen stops on a SIMULATED fill probability would
# let two models disagree about the same trade.
_MAKER_FILL_PROBABILITY_ENV = "AEGIS_MAKER_FILL_PROBABILITY"


def _maker_fill_probability(backtest=False):
    """The maker fill probability to plan against, or 0.0 for "unmeasured".

    0.0 is the safe answer in BOTH directions: it yields the taker
    floor (current behaviour, unchanged) and it makes the maker path a
    no-op rather than a guess. A value outside [0, 1] is a typo and
    must not silently become 0.0, which would read as "measured, and
    the answer is never" — raise instead, matching cost_model's rule.

    MEASURED BEFORE ASSUMED (2026-10-03)
    -----------------------------------
    Precedence:

    1. ``AEGIS_MAKER_FILL_PROBABILITY`` set -- the operator or the
       pre-registered trial value. Always wins, so the 30-fill gate in
       decision/maker_trial.py keeps meaning what it was written to
       mean.
    2. Otherwise the MEASURED maker share from the journal
       (learning/realised_fee_tier.py): the share of filled notional
       that was maker, once at least MIN_FILLS_FOR_MAKER_SHARE fills
       exist. This is the value that used to be assumed.
    3. Otherwise 0.0 -- unchanged.

    THE UPPER-BOUND CAVEAT, WHICH IS WHY #1 STILL WINS: the journal
    only ever sees FILLS. A rest that times out leaves no trace, so the
    measured share is the maker fraction of fills that happened, which
    can only overstate the probability that a placed rest fills as
    maker. It is an honest upper bound and a much better number than an
    assumption, and it is why it is allowed to plan stops only when
    nothing has been pinned. The unbiased denominator -- rests that
    were placed and never filled -- lives in
    decision/maker_evidence.py over maker_events.jsonl.
    """
    if backtest:
        return 0.0
    raw = os.environ.get(_MAKER_FILL_PROBABILITY_ENV, "").strip()
    if not raw:
        measured = _measured_fill_probability()
        return 0.0 if measured is None else measured
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            f"{_MAKER_FILL_PROBABILITY_ENV}={raw!r} is not a number"
        ) from None
    if not 0.0 <= value <= 1.0:
        raise ValueError(
            f"{_MAKER_FILL_PROBABILITY_ENV}={raw!r} must be in [0, 1]"
        )
    return value


def _measured_fill_probability():
    """The journal's measured maker share, or None when not earned.

    Fail-open by construction: any failure to read or aggregate the
    journal returns None, which is "no opinion", and the caller falls
    back to 0.0. A measurement layer that can raise into a trading
    decision would be worse than no measurement layer at all.
    """
    try:
        from learning.realised_fee_tier import measured_fill_probability

        value = measured_fill_probability()
    except Exception:  # noqa: BLE001 - measurement never blocks a decision
        return None
    if value is None:
        return None
    return max(0.0, min(float(value), 1.0))


def _maker_stop_floor(symbol=None, strategy=None, current_price=None,
                      atr=None, backtest=False):
    """The stop floor for THIS candidate's expected entry leg.

    Returns ``(floor, probability)``. ``probability`` is None when no
    maker fill rate is configured OR when this candidate will not rest
    — the signal to every geometry caller to use its own taker floor,
    which keeps the default path byte-identical.

    When a probability IS configured, the verdict is evaluated with the
    same function and the same three inputs the maker stamp further down
    uses, so the floor and the rest decision cannot disagree.
    """
    probability = _maker_fill_probability(backtest=backtest)
    if probability <= 0.0:
        return None, None
    verdict = maker_entry_decide(
        (strategy or {}).get("side") or "",
        level=(strategy or {}).get("rest_level") or current_price,
        price=current_price,
        atr=atr,
    )
    if not verdict or verdict.get("action") != "MAKER_REST":
        # This candidate will not rest, so it pays taker on the entry.
        return None, None
    return (
        min_stop_fraction(
            symbol,
            entry_leg="rest",
            maker_fill_probability=probability,
        ),
        probability,
    )


def _maker_wall_kwargs(probability):
    """The fee_wall kwargs matching a resolved maker fill probability.

    None means "no maker leg" -> the legacy two-argument call, so an
    unconfigured process takes the identical code path it took before
    this existed.
    """
    if not probability:
        return {}
    return {"entry_leg": "rest",
            "maker_fill_probability": probability}

from decision.trend_strength import TrendStrength
from decision.volatility_classifier import VolatilityClassifier
from decision.session_engine import SessionEngine
from decision.verdict_engine import VerdictEngine
from decision.narrative_engine import NarrativeEngine
from decision.prediction.next_candle_predictor import NextCandlePredictor


def _market_context_kwargs(analysis, candles, price):
    """Market-context kwargs for the research-candidate capture.

    Isolated in a helper because it must never be able to break a trading
    decision. The research hook is a DIAGNOSTIC: if computing context
    raised, it would take down every live decision to serve a corpus
    write. So this returns {} on any failure and the row is simply written
    without context fields — which the schema already handles with
    documented defaults.

    Session comes from the CANDLE timestamp (not the wall clock) for the
    same reason the rest of decide() does: a backtest crossing real
    midnight must not flip sessions mid-run.
    """
    try:
        from learning.corpus_schema import market_context

        analysis = analysis if isinstance(analysis, dict) else {}
        indicators = analysis.get("indicators") or {}
        stamp = candles[-1].get("time") if candles else None
        session = None
        if stamp is not None:
            from decision.session_engine import SessionEngine

            session = (SessionEngine().calculate_at(stamp) or {}).get(
                "session"
            )
        return {
            "context": market_context(
                candles,
                price,
                indicators=indicators,
                regime=analysis.get("regime"),
                session=session,
            )
        }
    except Exception:  # noqa: BLE001 - a diagnostic must never break a trade
        return {}


class DecisionEngine:

    def __init__(self):

        # Warm the ML confidence cache once (a single artefact read);
        # the layer stays a no-op until the trainer's ship gate passes.
        try:
            confidence_ai._shipped_model()
        except Exception:  # noqa: BLE001 - warmup is best-effort
            pass

        self.strategy = StrategyEngine()

        self.account_projection = AccountProjection()

        self.position_size = PositionSize()

        self.ai_score = AIScore()

        self.confluence = ConfluenceEngine()

        self.dynamic_confidence = DynamicConfidence()

        self.risk_score = RiskScore()

        self.portfolio_risk = PortfolioRisk()

        self.performance_risk = PerformanceRisk()

        self.execution_risk = ExecutionRisk()

        self.final_risk = FinalRisk()

        self.probability = ProbabilityEngine()

        self.trade_quality = TradeQuality()

        self.market_bias = MarketBias()

        self.market_state = MarketState()

        self.history = SignalHistory()

        self.signal_memory = SignalMemory()

        self.trade_filter = TradeFilter()

        self.trade_candidate = TradeCandidateEngine()

        self.position = PositionEvaluator()

        self.action = ActionEngine()

        self.entry_quality = EntryQuality()

        self.exit_engine = ExitEngine()

        self.volume = VolumeConfirmation()

        self.multi_timeframe = MultiTimeframeEngine()

        self.entry_trigger = EntryTrigger()

        self.trade_manager = TradeManager()

        self.dynamic_leverage = DynamicLeverage()

        self.multi_target = MultiTarget()

        self.trailing = TrailingStop()

        self.break_even = BreakEven()

        self.partial_exit = PartialExit()

        self.lifecycle = TradeLifecycle()

        self.statistics = TradeStatistics()

        self.journal = TradeJournal()

        self.trend_strength = TrendStrength()

        self.volatility = VolatilityClassifier()

        self.session = SessionEngine()

        self.verdict = VerdictEngine()

        self.narrative = NarrativeEngine()

        self.predictor = NextCandlePredictor()

    def decide(
        self,
        analysis,
        current_price,
        account_balance,
        candles,
        structure,
        setup,
        pullback,
        trigger,
        order_block,
        fvg,
        liquidity,
        premium_discount,
        supply_demand,
        position=None,
        higher_timeframe=None,
        trade_mode="SCALP",
        backtest=False,
        precomputed_5m=None,
        precomputed_15m=None,
    ):

        # Debug prints (26 MB/day of stdout in the always-on scanner):
        # gated per-call — backtests keep their evidence-trail blocks,
        # live ticks stay silent unless AEGIS_DEBUG=1.
        p = maybe_print(debug_enabled(backtest))

        # -------------------------------------------------
        # Strategy
        # -------------------------------------------------

        strategy = self.strategy.evaluate(
            analysis,
            symbol=analysis.get("symbol") or self.strategy.symbol,
        )

        strategy_side = strategy.get("side")

        if strategy_side not in ("BUY", "SELL"):

            strategy_side = strategy.get(
                "direction"
            )

        if strategy_side not in ("BUY", "SELL"):

            strategy_side = "WAIT"

        side = strategy_side

        # -------------------------------------------------
        # SHORT-SIDE KILL SWITCH (2026-10-03)
        # -------------------------------------------------
        # The short side is correctly SPECIFIED and correctly
        # EXECUTED -- it is not broken. Measured across every stored
        # export (1,596 trades):
        #
        #   * stops and targets sit on the correct side of entry for
        #     528/528 shorts and 1068/1068 longs. No inversion.
        #   * configured geometry is identical both ways: median 2.5R,
        #     same 3.0/2.5/2.0 distribution.
        #   * stop distance matches to 5% (0.850% long / 0.806% short).
        #
        # It simply loses. Shorts hit 1R on 50.6% of attempts but the
        # fee toll needs 57.9% to break even at that shape -- a 7.3pp
        # gap. Replaying all 528 shorts forward against the real 1m
        # archive across 42 geometry points found ZERO profitable
        # shapes under taker AND under maker fees (0/25 comparable
        # points positive either way).
        #
        # So the fix is not to tune the short side; there is no
        # profitable shape to tune toward. It is to stop taking it.
        # Pooled over stored exports that is worth +196.45 -- shorts
        # have consumed essentially the whole of the long side's
        # +202.01.
        #
        # Default OFF. Set AEGIS_DISABLE_SHORT_SIDE=1 to engage. It is
        # a kill switch, not a strategy change: every other path is
        # untouched, so flipping it back needs no round to re-derive.
        if side == "SELL" and os.environ.get(
            "AEGIS_DISABLE_SHORT_SIDE", "0"
        ) == "1":
            side = "WAIT"
            strategy_side = "WAIT"
            FUNNEL["short_side_blocked"] = (
                FUNNEL.get("short_side_blocked", 0) + 1
            )

        # -------------------------------------------------
        # Volume Confirmation
        # -------------------------------------------------

        volume = self.volume.confirm(
            candles,
        )

        # -------------------------------------------------
        # Multi Timeframe Confirmation
        # -------------------------------------------------

        higher = analysis.get(
            "higher_timeframes",
            {},
        )

        if "5m" in higher and "15m" in higher:

            mtf = self.multi_timeframe.analyze(
                analysis,
                higher["5m"],
                higher["15m"],
            )

        else:

            mtf = {
                "confirmed": False,
                "score": 0,
                "reasons": [],
            }

        # -------------------------------------------------
        # Entry Trigger
        # -------------------------------------------------

        trigger_confirmation = self.entry_trigger.confirm(
            candles,
            side,
        )

        FUNNEL["strategy_fired"] += 1 if side in ("BUY", "SELL") else 0

        # -------------------------------------------------
        # Stop Loss / Take Profit
        # -------------------------------------------------

        if side in ("BUY", "SELL"):

            atr = analysis["indicators"]["atr14"]

            # ---------------------------------------------
            # MAKER-AWARE FEE FLOOR (2026-10-03)
            #
            # Resolved HERE, before geometry, because the geometry
            # clamp is what actually sets the stop distance: every
            # stop is clamped UP to the fee floor before the wall
            # ever sees it. Making only the wall maker-aware admits
            # nothing -- measured 662/662 recorded trades already
            # sit at or above the taker floor (min 0.4743%).
            #
            # The inputs are exactly the ones the maker verdict uses
            # further down (strategy.rest_level, current_price,
            # atr14), so this and the verdict cannot disagree about
            # which level a rest would sit at.
            #
            # DEFAULT IS UNCHANGED: with no fill probability
            # configured this is the taker floor and every stop is
            # byte-identical to before. The floor only widens the
            # tradable set when an operator has actually measured a
            # maker fill rate and set it.
            # ---------------------------------------------
            _maker_floor, _maker_probability = _maker_stop_floor(
                symbol=analysis.get("symbol"),
                strategy=strategy,
                current_price=current_price,
                atr=atr,
                backtest=backtest,
            )

            # ---------------------------------------------
            # DATA-COLLECTION MODE (2026-10-03)
            # ---------------------------------------------
            # The project's motto is to collect trade data so
            # the model can learn to decide. That goal is not
            # the same as maximising pnl, and the economic
            # gates are exactly the ones that are wrong for
            # it: they answer "will this trade pay its fees",
            # which is not the question being asked.
            #
            # Collection mode stands the fee wall, the
            # TP-distance floor and the geometry stop clamp
            # down, and leaves the roster, the confidence
            # floors, regime alignment and every dampener
            # exactly where they are. The gates that remain
            # are the ones that ask whether the setup looks
            # like anything -- which is the question the
            # labels are meant to teach the model.
            #
            # 0.0, not None: None means "use the default
            # floor", and the default is the floor being
            # switched off.
            _collecting = _collection.economics_relaxed(
                backtest=backtest,
            )
            if _collecting:
                _maker_floor = 0.0
                _maker_probability = None

            # Strategy-owned geometry seam (2026-09-29, AMENDED 2026-10-02
            # after the round-8 autopsy):
            #
            # Round 8 proved the original seam was mode-blind and it
            # gutted swing: Donchian emits 1m-ATR stops (~0.5% of
            # price); honoring them on SWING replaced the wide
            # adaptive/15m swing stops (median 0.81%, TP 2.5R) and the
            # fee-distance gate then killed most swing candidates —
            # BTC swing Donchian collapsed 34 -> 7 trades and the wide
            # stop-out edge that made round 6's PF 1.66 died with it.
            # The trades that survived were byte-identical to the scalp
            # leg's (swing had lost its own geometry).
            #
            # amended contract:
            # - SWING: strategy levels are trusted only for strategies
            #   on the explicit swing-structural allowlist (ETH ADX —
            #   the validated ATR-geometry experiment, PF 1.34/1.38 in
            #   round 8). Everyone else gets the mode defaults that
            #   earned the round-6 evidence.
            # - SCALP: strategy levels are accepted only when they clear
            #   the fee wall AND the TP-distance floor; otherwise the
            #   fee-viable 5m scalp geometry takes over so the SIGNAL
            #   still trades instead of dying to economics. This is what
            #   un-blocks the reversion ports (their 0.1%-stop signals
            #   now fire with viable geometry instead of being silently
            #   dropped).
            structural_sl = strategy.get("structural_sl")
            structural_tp = strategy.get("structural_tp")
            structural_ok = (
                structural_sl is not None
                and structural_tp is not None
                and (
                    trade_mode != "SWING"
                    or strategy.get("strategy")
                    in SWING_STRUCTURAL_STRATEGIES
                )
            )
            if structural_ok:
                # Economics check (fee wall + TP-distance floor). A
                # geometry that cannot pay its fees is not a strategy
                # opinion worth honoring — fall through to mode
                # defaults so the trade still happens.
                try:
                    _stop_frac = abs(float(current_price) - float(structural_sl)) / float(current_price)
                    _tp_frac = abs(float(structural_tp) - float(structural_sl)) / float(structural_sl)
                except (TypeError, ValueError, ZeroDivisionError):
                    _stop_frac = 0.0
                    _tp_frac = 0.0
                structural_viable = (
                    _collecting
                    or (
                        clears_fee_wall(
                            current_price,
                            abs(float(current_price) - float(structural_sl)),
                            symbol=analysis.get("symbol"),
                            **_maker_wall_kwargs(_maker_probability),
                        )
                        and _tp_frac >= 0.0045
                    )
                )


                if trade_mode == "SCALP" and not structural_viable:
                    structural_ok = False
            # RESEARCH CAPTURE (2026-10-03)
            # -----------------------------
            # Record what the strategy PROPOSED and which rule
            # refused it, BEFORE the verdict is applied. This is
            # the only place that knows the answer.
            #
            # The engine-level recorder sits after `approved`, by
            # which point the fee wall has already discarded
            # ~99% of candidates -- it measured 0 on 12,000
            # candles. Capturing here is what turns "18 samples
            # per quarter" into thousands of labelled ones.
            #
            # No-op unless a recorder is installed (see
            # decision/research_hook.py). NO LOOK-AHEAD: this fires on
            # the current candle and knows nothing about what follows.
            if _research_hook.get_recorder() is not None:
                _research_hook.capture(
                    symbol=analysis.get("symbol") or "",
                    trade_mode=trade_mode,
                    price=current_price,
                    side=side,
                    strategy=strategy.get("strategy"),
                    # The strategy's own confidence, not the engine's
                    # final `confidence`, which is assigned further
                    # down and does not exist yet at the seam.
                    confidence=strategy.get("confidence"),
                    structural_sl=structural_sl,
                    structural_tp=structural_tp,
                    # Computed here rather than reused from the block
                    # above: the arithmetic is the same, but this
                    # hook also runs for candidates the strategy never
                    # gave geometry to -- which is itself a finding.
                    stop_fraction=(
                        abs(float(current_price) - float(structural_sl))
                        / float(current_price)
                        if (structural_sl is not None and current_price)
                        else 0.0
                    ),
                    tp_fraction=(
                        abs(float(structural_tp) - float(structural_sl))
                        / float(structural_sl)
                        if (structural_sl and structural_tp)
                        else 0.0
                    ),
                    # Recomputed here, not reused from the block
                    # below: `structural_viable` is only assigned
                    # inside `if structural_ok:`, and this hook also
                    # runs when the strategy proposed no geometry --
                    # which is precisely the case worth recording.
                    fee_wall_ok=(
                        clears_fee_wall(
                            current_price,
                            abs(float(current_price) - float(structural_sl)),
                            symbol=analysis.get("symbol"),
                            **_maker_wall_kwargs(_maker_probability),
                        )
                        if structural_sl is not None
                        else False
                    ),
                    tp_floor_ok=(
                        (abs(float(structural_tp) - float(structural_sl))
                         / float(structural_sl)) >= 0.0045
                        if (structural_sl and structural_tp)
                        else False
                    ),
                    structural_ok=structural_ok,
                    time=(candles[-1].get("time") if candles else None),
                    # MARKET CONTEXT (schema extension, 2026-10-04).
                    # The row used to carry only the strategy's own
                    # proposal, which left PM-2 with five features that
                    # were all functions of it, and left PM-4 with no
                    # market series at all. See learning/corpus_schema.py.
                    #
                    # Passed as ONE optional dict rather than a dozen
                    # named kwargs so this call site stays readable and
                    # the recorder's signature keeps its old shape for
                    # any other caller. All of it is entry-time: it reads
                    # the window up to and including the entry bar.
                    #
                    # `session` is computed HERE rather than reusing the
                    # variable further down (line ~1004) because that is
                    # evaluated AFTER this hook; reading it would capture
                    # a stale or unbound name. SessionEngine.calculate_at
                    # is pure and cheap, so it is recomputed on the same
                    # timestamp the rest of decide() will use.
                    **_market_context_kwargs(analysis, candles, current_price),
                )
            if (
                structural_ok
            ):
                # Strategy-owned geometry (see seam note above).
                sl = float(structural_sl)
                tp = float(structural_tp)
            else:
                if trade_mode == "SCALP":
                    # Fee-wall redesign (docs/SCALP_FEE_REDESIGN.md): scalp
                    # stops anchor to the 5m chart (2.2 x 5m ATR14, TP 3R)
                    # so the 0.118% round-trip fee is no longer larger than
                    # the entire stop distance. Live/paper refuse the 1m
                    # fallback (too tight to clear fees); backtests keep it
                    # for warm-up continuity only.
                    sl, tp, _atr_5m = scalp_levels(
                        side,
                        current_price,
                        candles,
                        precomputed_5m=precomputed_5m,
                        min_stop_fraction=_maker_floor,
                    )
                    if sl is None and not backtest:
                        side = "WAIT"

                if trade_mode != "SCALP" or sl is None:

                    # Swing fee-wall redesign (2026-09-20 round evidence):
                    # the 1m adaptive stop put ~0.28% of notional at risk on
                    # a multi-hour thesis — 361 of 561 BTC swing trades died
                    # within 15 minutes and fees ate ~42% of the risk per
                    # trade. Swing risk now anchors to the 15m chart
                    # (2.0 x 15m ATR14, TP unchanged at 2.5R); backtests fall
                    # back to the 1m path for warm-up continuity, live
                    # refuses the 1m fallback (same policy as scalp).
                    sl, tp, _atr_15m = swing_levels(
                        side,
                        current_price,
                        candles,
                        precomputed_15m=precomputed_15m,
                        min_stop_fraction=_maker_floor,
                    )
                    if sl is None and not backtest:
                        side = "WAIT"

                    if sl is None:

                        # Warm-up safety: adaptive_stop_loss can return None
                        # when the ATR is not yet computable. Downgrade to
                        # WAIT instead of crashing adaptive_take_profit on a
                        # None stop (found by the strategy-roster census
                        # probe, 2026-09-20).
                        sl = adaptive_stop_loss(
                            side,
                            current_price,
                            atr,
                        )
                        if sl is None:
                            side = "WAIT"

                        tp = adaptive_take_profit(
                            side,
                            current_price,
                            sl,
                        )

            rr = risk_reward(
                current_price,
                sl,
                tp,
            )

        else:

            sl = None
            tp = None
            rr = 0

        # -------------------------------------------------
        # Trade Filter
        # -------------------------------------------------

        filter_result = self.trade_filter.evaluate(
            setup,
            pullback,
            trigger_confirmation,
            volume,
            mtf,
            rr,
            order_block,
            fvg,
            liquidity,
            mode=trade_mode,
            strategy=strategy,
        )

        # -------------------------------------------------
        # Confluence
        # -------------------------------------------------

        confluence = self.confluence.calculate(
            structure,
            order_block,
            fvg,
            liquidity,
            premium_discount,
            supply_demand,
            volume,
            mtf,
            debug_enabled(backtest),
        )

        # -------------------------------------------------
        # Directional Confluence Gate
        # -------------------------------------------------

        strategy_side = side

        confluence_bias = confluence.get(
            "bias",
            "NEUTRAL",
        )

        bull_score = confluence.get(
            "bull_score",
            0,
        )

        bear_score = confluence.get(
            "bear_score",
            0,
        )

        directional_conflict = False

        if strategy_side == "BUY":

            if (
                confluence_bias == "SELL"
                and bear_score >= 60
            ):

                directional_conflict = True

        elif strategy_side == "SELL":

            if (
                confluence_bias == "BUY"
                and bull_score >= 60
            ):

                directional_conflict = True

        if directional_conflict:

            FUNNEL["gate_confluence_conflict"] += 1
            side = "WAIT"

        # -------------------------------------------------
        # FEE-DISTANCE + CONFLUENCE-COUNT GATES (approved)
        # Fee: TP must be >=0.45% of entry so fees are <=25% of
        # a win at 0.118% round-trip. Confluence: at least 2
        # directional reasons required (single-indicator triggers
        # caused the 12-22% WR baseline).
        # -------------------------------------------------

        if side in ("BUY", "SELL") and sl is not None and tp is not None:
            try:
                tp_dist_pct = abs(float(tp) - float(current_price)) / float(
                    current_price
                )
            except (TypeError, ValueError, ZeroDivisionError):
                tp_dist_pct = 0
            # Collection mode stands this down: it is an ECONOMIC gate
            # (fees must stay <=25% of a win), and standing the economic
            # gates down is the entire point of the mode. The 0.0045 was
            # hardcoded here, so the documented "TP-distance floor
            # removed in collection mode" was not actually true -- the
            # funnel showed gate_tp_distance_floor rejecting every
            # remaining candidate before it could be collected.
            tp_floor = (
                0.0
                if _collection.economics_relaxed(backtest=backtest)
                else 0.0045
            )
            if tp_dist_pct < tp_floor:
                FUNNEL["gate_tp_distance_floor"] += 1
                side = "WAIT"
            elif _collecting:
                # Collection mode: the fee wall does not get a vote.
                # It sat in the `else` branch of the TP floor, so once
                # the TP floor was relaxed it became the next blocker
                # -- collection mode widened one gate only to hit the
                # one immediately behind it. Skip it explicitly.
                FUNNEL["gate_fee_wall_waived_collection"] += 1
            else:
                # Fee-to-risk wall (2026-09-20 round evidence): reject
                # entries whose round-trip fees exceed 25% of the stop
                # distance. Quantity-independent (sizing cancels), so
                # this is a pure property of the entry geometry.
                try:
                    stop_distance = abs(
                        float(current_price) - float(sl)
                    )
                except (TypeError, ValueError):
                    stop_distance = 0.0
                if not clears_fee_wall(
                    current_price,
                    stop_distance,
                    symbol=analysis.get("symbol"),
                    **_maker_wall_kwargs(_maker_probability),
                ):
                    FUNNEL["gate_fee_wall"] += 1
                    side = "WAIT"
            if side in ("BUY", "SELL"):
                reasons = confluence.get("reasons", []) or []
                if len(reasons) < 2:
                    FUNNEL["gate_confluence_count"] += 1
                    side = "WAIT"

        # -------------------------------------------------
        # STRATEGY CONFLICT
        # -------------------------------------------------

        if strategy.get("valid") is False:

            FUNNEL["gate_strategy_invalid_late"] += 1
            side = "WAIT"

        if side == "WAIT":

            FUNNEL["decided_wait"] += 1

        if side == "WAIT":

            sl = None
            tp = None
            rr = 0

        # -------------------------------------------------
        # Directional Gate Debug
        # -------------------------------------------------

        p(
            "\n========== DIRECTIONAL GATE =========="
        )

        p(
            "Strategy Side       :",
            strategy_side,
        )

        p(
            "Confluence Bias     :",
            confluence_bias,
        )

        p(
            "Bull Score          :",
            bull_score,
        )

        p(
            "Bear Score          :",
            bear_score,
        )

        p(
            "Directional Conflict:",
            directional_conflict,
        )

        p(
            "Final Candidate Side:",
            side,
        )

        p(
            "=======================================\n"
        )

        # -------------------------------------------------
        # AI Score
        # -------------------------------------------------

        ai_score = self.ai_score.calculate(
            setup,
            structure,
            pullback,
            trigger,
            volume,
            mtf,
            rr,
        )

        # -------------------------------------------------
        # Market Analysis
        # -------------------------------------------------

        trend_strength = self.trend_strength.calculate(
            analysis,
            structure,
        )

        volatility = self.volatility.calculate(
            analysis,
        )

        # Session derived from the ANALYZED CANDLE's timestamp, not the
        # wall clock: a backtest crossing real midnight must not flip
        # ASIA→LONDON mid-run (this was the A/B signature instability,
        # 2026-10-01 — 2124 vs 2128 decisions on identical data because
        # the baseline and rerun straddled a UTC session boundary). For
        # live ticks the last candle is the current minute, so this is
        # the same answer the wall clock gave, minus the nondeterminism.
        last_ts = analysis["candles"][-1].get("time")
        if last_ts is not None:
            session = self.session.calculate_at(last_ts)
        else:
            session = self.session.calculate()

        regime_score = self.calculate_regime_score(
            analysis,
            side,
        )
        
        # -------------------------------------------------
        # Dynamic Confidence
        # -------------------------------------------------

        base_confidence = self.dynamic_confidence.calculate(
            analysis,
            strategy,
        )

        confidence = (
            base_confidence * 0.30
            + confluence["score"] * 0.30
            + ai_score["score"] * 0.20
            + trend_strength["score"] * 0.10
            + regime_score * 0.05
            + volatility["score"] * 0.05
        )

        # -------------------------------------------------
        # Market Risk
        # -------------------------------------------------

        market_risk = self.risk_score.calculate(
            analysis,
        )

        # -------------------------------------------------
        # Statistics
        # -------------------------------------------------

        stats = self.statistics.summary()

        # -------------------------------------------------
        # Portfolio Risk
        # -------------------------------------------------

        portfolio_risk = self.portfolio_risk.calculate(
            account_balance,
            stats,
        )

        # -------------------------------------------------
        # Performance Risk
        # -------------------------------------------------

        performance_risk = self.performance_risk.calculate(
            stats,
        )

        # -------------------------------------------------
        # Execution Risk
        # -------------------------------------------------

        execution_risk = self.execution_risk.calculate(
            rr,
            volume,
            mtf,
        )

        # -------------------------------------------------
        # Final Risk
        # -------------------------------------------------

        final_risk = self.final_risk.calculate(
            market_risk,
            portfolio_risk["score"],
            performance_risk["score"],
            execution_risk["score"],
        )

        risk_score = final_risk["score"]

        p("\n========== CONFIDENCE DEBUG ==========")
        p("Base Confidence :", base_confidence)
        p("Confluence      :", confluence["score"])
        p("AI Score        :", ai_score["score"])
        p("Trend Strength  :", trend_strength["score"])
        p("Regime          :", regime_score)
        p("Volatility      :", volatility["score"])
        p("Risk Score      :", risk_score)
        p("=======================================\n")

        confidence -= risk_score * 0.10

        confidence = round(
            max(
                0,
                min(
                    confidence,
                    100,
                ),
            )
        )

        # -------------------------------------------------
        # CORRELATION TAX (Markowitz applied)
        #
        # A same-side open position on a correlated symbol (BTC/ETH)
        # concentrates portfolio risk; the new candidate pays a
        # confidence tax. Bound HERE — before trade quality, the
        # verdict, and the trade candidate consume `confidence` —
        # so every consumer sees the same taxed number. The fixed
        # factor can never zero a candidate, but because verdict
        # bands are confidence-thresholded it CAN demote one across
        # a band (HIGH CONVICTION -> WATCH), and the standing verdict
        # thresholds then govern execution. That demotion is the
        # intended portfolio-risk behavior. See
        # decision/risk/correlation_tax.py.
        # -------------------------------------------------

        try:
            from decision.risk.correlation_tax import evaluate as corr_evaluate
            from decision.risk.open_paper_positions import open_paper_positions

            corr_multiplier, corr_reason = corr_evaluate(
                analysis.get("symbol"),
                side,
                open_paper_positions(),
            )
            confidence = int(
                round(confidence * corr_multiplier)
            )
            if corr_multiplier < 1.0:
                p(
                    f"Correlation tax x{corr_multiplier:.2f} ({corr_reason})"
                )
        except Exception:  # noqa: BLE001 - portfolio guard must never block a decision
            pass

        risk_level = final_risk["level"]

        # -------------------------------------------------
        # Market Probability
        # -------------------------------------------------

        probability = self.probability.calculate(
            analysis,
            structure,
            order_block,
            fvg,
            liquidity,
            volume,
            mtf,
            debug=debug_enabled(backtest),
        )

        # -------------------------------------------------
        # Trade Quality
        # -------------------------------------------------

        trade_quality = self.trade_quality.calculate(
            analysis,
            strategy,
            confidence,
            probability,
            risk_score,
            confluence,
        )

        # -------------------------------------------------
        # Market Information
        # -------------------------------------------------

        market_edge = max(
            probability["bull"],
            probability["bear"],
        )

        market_bias = self.market_bias.calculate(
            analysis,
        )

        market_state = self.market_state.calculate(
            analysis,
        )

        # TRANSITION ban part 2 (approved): market_state defaults to
        # TRANSITION unless trending-strong/ranging/volatile. Block it
        # here as well — strategy_engine only sees analysis regime.
        if market_state == "TRANSITION" and side in ("BUY", "SELL"):
            side = "WAIT"
            sl = None
            tp = None
            rr = 0

        # -------------------------------------------------
        # Dynamic Leverage
        # -------------------------------------------------

        # Risk percent scales with available leverage for small accounts.
        # A $1 account at 150x needs more than 1% risk per trade to take
        # meaningful position sizes (1% = ~3 XRP lots at current prices).
        # The user's live experience: 10 lots cost ~$0.10-0.20, so 5-10%
        # risk per trade is the zone where small accounts can actually move.
        # Higher risk on small accounts is intentional: with $1 you cannot
        # wait for perfect setups, you have to take what the market gives.
        small_account_risk = False
        if account_balance is not None:
            try:
                _bal = float(account_balance)
            except (TypeError, ValueError):
                _bal = 0.0
            if _bal > 0 and _bal < 10:
                small_account_risk = True
        if small_account_risk:
            # Small account: risk scales up so positions are tradeable.
            # 5% for LOW, 7% for MEDIUM, 10% for HIGH at sub-$10 balances.
            risk_percent = {
                "LOW": 0.05,
                "MEDIUM": 0.07,
                "HIGH": 0.10,
            }.get(
                risk_level,
                0.10,
            )
        else:
            risk_percent = {
                "LOW": 0.02,
                "MEDIUM": 0.015,
                "HIGH": 0.01,
            }.get(
                risk_level,
                0.01,
            )

        # Per-symbol exchange cap (config.instruments.max_leverage).
        # XRPUSD lists 100x; the old hardcoded 150x was not offered by
        # the exchange and would be refused on a live order.
        from config.instruments import max_leverage as _max_leverage

        leverage = self.dynamic_leverage.calculate(
            balance=account_balance,
            maximum_leverage=_max_leverage(analysis.get("symbol")),
        )

        # -------------------------------------------------
        # LIQUIDATION CEILING CLAMP (2026-10-10)
        #
        # The entry-side guard (decision/risk/liquidation.check_entry)
        # is a HARD veto: a candidate whose stop sits outside its
        # liquidation price is not execution_ready. On a sub-$5 balance
        # DynamicLeverage resolves 100x, and at 100x liquidation is
        # ~0.25% away while the fee wall forces a 0.472% stop — so EVERY
        # XRP candidate was vetoed and the funnel starved at
        # execution_ready no matter how good the signal was.
        #
        # The guard vetoes the LEVERAGE, not the trade (its own test
        # suite pins this). So the engine must not hand the candidate
        # layer a leverage that is already known to be untradeable:
        # clamp to safe_leverage_for_stop() for THIS stop geometry.
        # The same XRP signal that was refused at 100x passes at the
        # ~68x ceiling — nothing about the strategy changes, only the
        # margin the position opens with.
        #
        # Unleveraged / no-stop paths are untouched: the clamp only
        # bites when a stop exists and the ceiling is computable.
        # -------------------------------------------------
        if (
            side in ("BUY", "SELL")
            and sl is not None
            and current_price
        ):
            try:
                from decision.risk.liquidation import (
                    safe_leverage_for_stop,
                )

                _stop_fraction = (
                    abs(float(current_price) - float(sl))
                    / float(current_price)
                )
                _ceiling = safe_leverage_for_stop(_stop_fraction)
                if (
                    _ceiling is not None
                    and leverage > float(_ceiling)
                ):
                    FUNNEL["leverage_clamped_to_ceiling"] += 1
                    leverage = float(_ceiling)
            except Exception:  # noqa: BLE001 - clamp is fail-open
                pass

        # -------------------------------------------------
        # CANDIDATE SIDE
        # -------------------------------------------------

        candidate_side = (
            side
            if side in ("BUY", "SELL")
            else "WAIT"
        )

        candidate_sl = (
            sl
            if candidate_side in ("BUY", "SELL")
            else None
        )

        candidate_tp = (
            tp
            if candidate_side in ("BUY", "SELL")
            else None
        )

        # -------------------------------------------------
        # ACCOUNT PROJECTION
        # -------------------------------------------------

        account_projection = self.account_projection.calculate(
            balance=account_balance,
            entry=(
                current_price
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            stop_loss=(
                candidate_sl
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            take_profit=(
                candidate_tp
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            leverage=(
                leverage
                if candidate_side in ("BUY", "SELL")
                else 1
            ),
            risk_percent=risk_percent,
            maximum_leverage=_max_leverage(analysis.get("symbol")),
        )

        p("\n========== ACCOUNT PROJECTION ==========")
        p("Balance            :", account_balance)
        p("Entry              :", account_projection.get("entry"))
        p("Stop Loss          :", account_projection.get("stop_loss"))
        p("Take Profit        :", account_projection.get("take_profit"))
        p("Recommended Leverage:",
              account_projection.get("leverage"))
        p("Recommended Leverage :",
              account_projection.get("recommended_leverage"))
        p("Required Leverage  :",
              account_projection.get("required_leverage"))
        p("Maximum Leverage   :",
              account_projection.get("maximum_leverage"))
        p("Margin Required    :",
              account_projection.get("margin_required"))
        p("Available Margin   :",
              account_projection.get("available_margin"))
        p("Affordable         :",
              account_projection.get("affordable"))
        p("Valid              :",
              account_projection.get("valid"))
        p("=========================================\n")

        # -------------------------------------------------
        # FINAL VERDICT
        # -------------------------------------------------

        p("\n========== VERDICT INPUT DEBUG ==========")
        p("Confidence       :", confidence)
        p("Bull Probability :", probability["bull"])
        p("Bear Probability :", probability["bear"])
        p("Trade Quality    :", trade_quality)
        p("Leverage         :", leverage)
        p("Risk Score       :", risk_score)
        p("Market State     :", market_state)
        p("=========================================\n")

        verdict = self.verdict.calculate(
            confidence,
            probability,
            trade_quality,
            leverage,
            risk_score,
            market_state,
            trigger_confirmed=trigger_confirmation.get(
                "confirmed",
                False,
            ),
            volume_confirmed=volume.get(
                "confirmed",
                False,
            ),
            mtf_confirmed=mtf.get(
                "confirmed",
                False,
            ),
            mode=trade_mode,
        )

        # -------------------------------------------------
        # TRADE CANDIDATE
        # -------------------------------------------------

        candidate_strategy = dict(strategy)

        candidate_strategy["side"] = (
            side
            if side in ("BUY", "SELL")
            else None
        )

        candidate = self.trade_candidate.evaluate(
            strategy=candidate_strategy,
            confluence=confluence,
            trade_filter=filter_result,
            account_projection=account_projection,
            entry=(
                current_price
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            stop_loss=(
                candidate_sl
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            take_profit=(
                candidate_tp
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            confidence=confidence,
            verdict=verdict,
            # The leverage this candidate would actually open at. ONE
            # number, computed once above via DynamicLeverage (100x for an
            # XRP-sized balance, capped at the venue's per-symbol limit)
            # and now handed to the candidate layer too — the entry-side
            # liquidation veto needs it, and until 2026-10-10 it was never
            # passed (the guard read a name that did not exist and the
            # NameError was swallowed, so the veto never fired).
            leverage=(
                leverage
                if candidate_side in ("BUY", "SELL")
                else None
            ),
            # Per-strategy floor from config (round-8 autopsy): the
            # candidate layer previously enforced a hardcoded 70 over
            # every strategy, silently voiding the configured floors
            # (62-65 for the reversion ports) and zeroing their trades.
            minimum_confidence=collection_confidence_floor(
                analysis.get("symbol"),
                base_strategy_name(strategy.get("strategy") or ""),
                backtest=backtest,
            ),
        )

        candidate["symbol"] = analysis.get("symbol")

        # Maker-entry verdict (decision.risk.maker_entry): with the
        # geometry set above (candidate entry level), decide whether
        # this entry rests post-only at the level (maker fee) or takes
        # (market). Dampen-only: informational for the execution layer
        # — it never changes execution_ready or the verdict itself.
        #
        # A strategy's `rest_level` WINS over the decision entry price
        # when present. Reversion strategies enter AT the extreme, so
        # entry == current price and the arithmetic below saw distance
        # 0 on every single candle -> TAKER, always. They never had a
        # maker path at all. rest_level is the flush/fade price they
        # are genuinely willing to wait for, which is what a resting
        # limit needs.
        _maker_level = (
            (strategy or {}).get("rest_level") or candidate.get("entry")
        )
        if _maker_level and current_price:
            candidate["maker_entry"] = maker_entry_decide(
                candidate.get("side") or "",
                level=_maker_level,
                price=current_price,
                atr=(analysis.get("indicators") or {}).get("atr14"),
            )

        # -------------------------------------------------
        # VOLUME PERIODICITY CONTEXT (Chen/Kalman applied)
        #
        # How this UTC hour typically trades vs the day's norm,
        # from the nightly volume profile. Attached as context for
        # the ML feature path and session research; informational
        # here (no dampening until the evidence earns it).
        # -------------------------------------------------

        try:
            from learning.periodicity import bucket_ratio

            candles_for_time = analysis.get("candles") or []
            candle_time = (
                candles_for_time[-1].get("time") if candles_for_time else None
            )
            ratio, bucket = bucket_ratio(candidate.get("symbol"), candle_time)
            if ratio is not None:
                candidate["volume_bucket_ratio"] = ratio
                candidate["volume_bucket"] = bucket
        except Exception:  # noqa: BLE001 - context enrichment is best-effort
            pass

        p("\n========== TRADE CANDIDATE ==========")
        p("Valid       :", candidate["valid"])
        p("Side        :", candidate["side"])
        p("Strategy    :", candidate["strategy"])
        p("Confidence  :", candidate["confidence"])
        p("Reasons     :", candidate["reasons"])
        p("Warnings    :", candidate["warnings"])
        p("=====================================\n")

        # -------------------------------------------------
        # FINAL EXECUTION AUTHORITY
        # -------------------------------------------------

        p("\n========== VERDICT DEBUG ==========")
        p("Verdict :", verdict)
        p("Candidate Valid :", candidate["valid"])
        p("Candidate Side  :", candidate["side"])
        p("===================================\n")

        execution_side = "WAIT"

        FUNNEL["candidate_valid"] += 1 if candidate.get("valid") else 0
        FUNNEL["candidate_invalid"] += 0 if candidate.get("valid") else 1
        FUNNEL["verdict_execute_grade"] += 1 if verdict.get("verdict") in (
            "EXECUTE", "HIGH CONVICTION", "GOOD"
        ) else 0

        if candidate["valid"]:

            verdict_name = verdict.get(
                "verdict",
                "NO TRADE",
            )

            trigger_confirmed = filter_result.get(
                "trigger_confirmed",
                False,
            )

            volume_confirmed = filter_result.get(
                "volume_confirmed",
                False,
            )

            mtf_confirmed = filter_result.get(
                "mtf_confirmed",
                False,
            )

            # -------------------------------------------------
            # CONFIRMATION AUTHORITY
            # -------------------------------------------------

            if trade_mode == "SCALP":

                confirmation_ready = (
                    trigger_confirmed
                    and (
                        volume_confirmed
                        or mtf_confirmed
                    )
                )

            else:

                confirmation_ready = (
                    trigger_confirmed
                    and volume_confirmed
                    and mtf_confirmed
                )

            if (
                verdict_name in (
                    "EXECUTE",
                    "HIGH CONVICTION",
                    "GOOD",
                )
                and confirmation_ready
            ):

                execution_side = candidate["side"]

            elif (
                verdict_name in (
                    "EXECUTE",
                    "HIGH CONVICTION",
                    "GOOD",
                )
                and not confirmation_ready
            ):

                FUNNEL["gate_confirmations"] += 1
                execution_side = "WAIT"

        # -------------------------------------------------
        # POSITION SIZE
        # -------------------------------------------------

        if execution_side in ("BUY", "SELL"):

            qty = self.position_size.calculate(
                balance=account_balance,
                entry=current_price,
                stop_loss=sl,
                risk_percent=risk_percent,
                leverage=leverage,
                symbol=analysis.get("symbol"),
            )

        else:

            qty = 0

        # -------------------------------------------------
        # Position State
        # -------------------------------------------------

        position_state = self.position.evaluate(
            position,
            {
                "side": execution_side,
            },
        )

        # -------------------------------------------------
        # Action
        # -------------------------------------------------

        action = self.action.calculate(
            strategy,
            confidence,
            probability,
            risk_score,
            position,
        )

        # -------------------------------------------------
        # Entry Quality
        # -------------------------------------------------

        entry_quality = self.entry_quality.calculate(
            confidence,
            probability,
            risk_score,
        )

        # -------------------------------------------------
        # Exit Signal
        # -------------------------------------------------

        exit_signal = self.exit_engine.calculate(
            position,
            confidence,
            probability,
        )

        # -------------------------------------------------
        # Trade Management
        # -------------------------------------------------

        if backtest:

            trade_status = {
                "status": "BACKTEST",
                "closed": False,
                "trade": None,
            }

        else:

            trade_status = self.trade_manager.manage(
                current_price,
            )

        # -------------------------------------------------
        # Targets
        # -------------------------------------------------

        targets = self.multi_target.calculate(
            execution_side,
            current_price,
            sl,
        )

        # -------------------------------------------------
        # Trailing Stop
        # -------------------------------------------------        # Entry reference for the trailing layer: the OPEN position's own
        # entry when there is one, else the current price (the pre-existing
        # behaviour for a flat decision). The adaptive trail needs the real
        # entry to know whether the stop is locking profit or still on the
        # losing side, where the fee wall binds.

        position_entry = current_price

        if isinstance(position, dict):

            try:

                position_entry = float(

                    position.get("entry")

                    or position.get("entry_price")

                    or current_price

                )

            except (TypeError, ValueError):

                position_entry = current_price

        trailing_stop = self.trailing.calculate(

            execution_side,

            position_entry,

            current_price,

            sl,

            analysis["indicators"]["atr14"],

            symbol=analysis.get("symbol"),

            balance=account_balance,

            quantity=(qty if isinstance(qty, (int, float)) else None),

        )

        # Trailing take-profit (2026-10-09): the entry-time target stops
        # being a hard cap once the trade has earned its activation
        # multiple of profit; from there it trails the running extreme,
        # so a runner keeps running instead of exiting inside a fixed
        # window. None until then — the early trade keeps its target.

        try:

            trailing_take_profit = trail_take_profit(

                side=execution_side,

                entry=position_entry,

                current_price=current_price,

                current_tp=tp,

                initial_stop=sl,

                symbol=analysis.get("symbol"),

            )

        except (TypeError, ValueError, ZeroDivisionError):

            trailing_take_profit = None

        # -------------------------------------------------
        # Break Even
        # -------------------------------------------------

        break_even_stop = self.break_even.calculate(
            execution_side,
            current_price,
            current_price,
            trailing_stop,
        )

        # -------------------------------------------------
        # Partial Exit
        # -------------------------------------------------

        partial_exit = self.partial_exit.calculate(
            execution_side,
            current_price,
            tp,
        )

        # -------------------------------------------------
        # Lifecycle
        # -------------------------------------------------

        lifecycle = self.lifecycle.evaluate(
            position,
            {
                "side": execution_side,
            },
        )

        # -------------------------------------------------
        # Prediction
        # -------------------------------------------------

        prediction = self.predictor.predict(
            analysis,
            structure,
            setup,
            trigger,
        )

        # -------------------------------------------------
        # Narrative
        # -------------------------------------------------

        narrative = self.narrative.build(
            analysis,
            structure,
            order_block,
            fvg,
            liquidity,
            premium_discount,
            volume,
            mtf,
            strategy,
            rr,
            confidence,
        )

        trade_management = trade_status

        # -------------------------------------------------
        # Journal
        # -------------------------------------------------

        if (
            execution_side != "WAIT"
            and not backtest
        ):

            self.journal.record(
                {
                    "symbol": analysis["symbol"],
                    "strategy": strategy["strategy"],

                    # Preserve every independently evaluated strategy so the
                    # research backtest can measure candidates without changing the
                    # conflict-resolved execution decision.
                    "strategies": strategy.get("strategies", []),
                    "side": execution_side,
                    "entry": current_price,
                    "exit": None,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "confidence": confidence,
                    "risk": risk_level,
                    "pnl": 0,
                    "result": "OPEN",
                }
            )

        journal = self.journal.history()

        # -------------------------------------------------
        # Statistics Update
        # -------------------------------------------------

        # -------------------------------------------------
        # Signal Memory
        #
        # Signal memory is a LIVE execution protection layer.
        # It must not suppress historical backtest signals.
        # -------------------------------------------------

        if backtest:

            memory_allowed = True

        else:

            memory_allowed = self.signal_memory.check(
                execution_side,
                current_price,
            )

            if not memory_allowed:

                execution_side = "WAIT"

        decision_data = {

            "trade": execution_side != "WAIT",

            "side": execution_side,

            "confidence": confidence,

            "entry": (
                current_price
                if execution_side != "WAIT"
                else None
            ),

            "position_size": qty,

            "position": position,

        }

        if not backtest:

            self.history.save(
                decision_data,
            )

        signal_history = (
            []
            if backtest
            else self.history.get()
        )

        p("\n===== DECISION ENGINE =====")
        p("Strategy :", strategy["strategy"])
        p("Side     :", execution_side)
        p("Approved :", filter_result["approved"])
        p("===========================\n")

        p("\n========== FILTER ==========")
        p(filter_result)
        p("============================")

        return {

            "market_pulse": analysis["recommendation"],

            "strategy": strategy["strategy"],

            "valid": candidate["valid"],

            "bias": side,

            "side": execution_side,

            "entry": (
                current_price
                if execution_side != "WAIT"
                else None
            ),

            "stop_loss": (
                sl
                if execution_side != "WAIT"
                else None
            ),

            "take_profit": (
                tp
                if execution_side != "WAIT"
                else None
            ),

            "leverage": (
                leverage
                if execution_side != "WAIT"
                else 1
            ),

            # Position sizing is not implemented yet.
            "position_size": qty,

            "confidence": confidence,

            "holding_confidence": confidence,

            "position": position,

            "risk": risk_level,

            "risk_score": risk_score,

            "bull_probability": probability["bull"],

            "bear_probability": probability["bear"],

            "trade_quality": trade_quality,

            "trade_grade": trade_quality,

            "market_edge": market_edge,

            "market_bias": market_bias,

            "market_state": market_state,

            "action": action,

            "entry_quality": entry_quality,

            "exit_signal": exit_signal,

            "position_status": position_state["status"],

            "position_message": position_state["message"],

            "analysis": analysis,

            "signal_history": signal_history,

            "journal": journal,

            "statistics": stats,

            "lifecycle": lifecycle,

            "trade_status": trade_status,

            "reasons": (
                confluence["reasons"]
                + filter_result["reasons"]
                + portfolio_risk["reasons"]
                + performance_risk["reasons"]
                + execution_risk["reasons"]
            ),

            "score": ai_score["score"],

            "score_breakdown": ai_score["breakdown"],

            "confluence": confluence,

            "filter": filter_result,

            "probability": probability,

            "volume": volume,

            "mtf": mtf,

            "rr": rr,

            "trend_strength": trend_strength,

            "volatility": volatility,

            "session": session,

            "recommended_leverage": (
                leverage
                if execution_side != "WAIT"
                else 1
            ),

            "prediction": prediction,

            "narrative": narrative,

            "trade_management": trade_management,

            "verdict": verdict,

            "targets": targets,

            "trailing_stop": trailing_stop,

            "trailing_take_profit": trailing_take_profit,

            "break_even": break_even_stop,

            "partial_exit": partial_exit,

            "win_rate": stats["win_rate"],

            "profit_factor": stats["profit_factor"],

            "expectancy": stats["expectancy"],

            "trade": execution_side != "WAIT",

            "account_projection": account_projection,

            "trade_candidate": candidate,

            # -----------------------------------------------------
            # DECISION LATENCY ORIGIN (2026-10-02)
            #
            # The instant the FINAL decision is taken. Everything
            # downstream - queueing, pre-trade reads, submission, ack,
            # fill - is measured against this, which is the only
            # definition of "latency" that means anything operationally:
            # how long after we KNEW did the order reach the exchange?
            #
            # Wall-clock epoch ms (not perf_counter) on purpose: this
            # stamp must survive being written to disk and compared
            # across process restarts and across the separate recorder
            # poll that catches the fill. Intra-tick phase spans use
            # perf_counter instead, where monotonicity matters more
            # than absolute comparability.
            # -----------------------------------------------------
            "decided_at_epoch_ms": time.time() * 1000.0,
        }

    def calculate_regime_score(self, analysis, side):
    

        side = str(side or "").upper()

        higher_timeframes = analysis.get("higher_timeframes", {})

        if not isinstance(higher_timeframes, dict):
            higher_timeframes = {}

        scores = []

        for timeframe in ("5m", "15m", "1h"):
            data = higher_timeframes.get(timeframe)

            if not isinstance(data, dict):
                continue

            trend = str(data.get("trend", "")).upper()
            strength = str(data.get("strength", "")).upper()
            regime = str(data.get("regime", "")).upper()

            score = 50

            if side == "BUY":
                if trend == "BULLISH":
                    score += 25
                elif trend == "BEARISH":
                    score -= 25

            elif side == "SELL":
                if trend == "BEARISH":
                    score += 25
                elif trend == "BULLISH":
                    score -= 25

            if strength == "STRONG":
                score += 15
            elif strength == "MODERATE":
                score += 10
            elif strength == "WEAK":
                score -= 5

            if side == "BUY" and "TRENDING_BEAR" in regime:
                score -= 15

            elif side == "SELL" and "TRENDING_BULL" in regime:
                score -= 15

            scores.append(max(0, min(score, 100)))

        if not scores:
            return 50

        return round(sum(scores) / len(scores))


    # NOTE (2026-10-04, not my edit): an in-flight change from another
    # thread lost the `def` keyword here and left
    # decision/decision_engine.py unparseable, which breaks EVERY
    # import in the repo -- the demo autopilot, the test suite and the
    # engine itself. Restoring the keyword is the minimal repair that
    # unblocks it; the method is unreferenced (callers use
    # calculate_regime_score at :1067), so nothing behavioural depends
    # on it. Flagging rather than silently reworking someone else's
    # in-progress change.
    def regime_score(self, analysis, side):
    

        side = str(side or "").upper()

        higher_timeframes = analysis.get("higher_timeframes", {})

        if not isinstance(higher_timeframes, dict):
            higher_timeframes = {}

        scores = []

        for timeframe in ("5m", "15m", "1h"):
            data = higher_timeframes.get(timeframe)

            if not isinstance(data, dict):
                continue

            trend = str(data.get("trend", "")).upper()
            strength = str(data.get("strength", "")).upper()
            regime = str(data.get("regime", "")).upper()

            score = 50

            if side == "BUY":
                if trend == "BULLISH":
                    score += 25
                elif trend == "BEARISH":
                    score -= 25

            elif side == "SELL":
                if trend == "BEARISH":
                    score += 25
                elif trend == "BULLISH":
                    score -= 25

            if strength == "STRONG":
                score += 15
            elif strength == "MODERATE":
                score += 10
            elif strength == "WEAK":
                score -= 5

            if side == "BUY" and "TRENDING_BEAR" in regime:
                score -= 15

            elif side == "SELL" and "TRENDING_BULL" in regime:
                score -= 15

            scores.append(max(0, min(score, 100)))

        if not scores:
            return 50

        return round(sum(scores) / len(scores))
