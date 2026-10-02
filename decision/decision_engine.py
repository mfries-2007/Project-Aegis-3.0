"""
Professional Decision Engine
"""

import strategy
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
from decision.risk.fee_wall import clears_fee_wall
from config.strategy_config import get_min_confidence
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

# Swing-structural allowlist (round-8 autopsy, 2026-10-02): strategies
# whose own geometry is VALIDATED for swing and may therefore override
# the swing defaults. ETH ADX Pullback's ATR-scaled geometry is the
# only member — it printed PF 1.34/1.38 in round 8 under exactly these
# levels. Everything else on swing uses the mode geometry that earned
# round 6's evidence (Donchian wide stops, PF 1.66, 34 trades).
SWING_STRUCTURAL_STRATEGIES = {
    "ETH ADX Pullback",
}

from decision.trend_strength import TrendStrength
from decision.volatility_classifier import VolatilityClassifier
from decision.session_engine import SessionEngine
from decision.verdict_engine import VerdictEngine
from decision.narrative_engine import NarrativeEngine
from decision.prediction.next_candle_predictor import NextCandlePredictor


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
                    clears_fee_wall(current_price, abs(float(current_price) - float(structural_sl)))
                    and _tp_frac >= 0.0045
                )
                if trade_mode == "SCALP" and not structural_viable:
                    structural_ok = False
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
            if tp_dist_pct < 0.0045:
                FUNNEL["gate_tp_distance_floor"] += 1
                side = "WAIT"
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
                if not clears_fee_wall(current_price, stop_distance):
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

        risk_percent = {
            "LOW": 0.02,
            "MEDIUM": 0.015,
            "HIGH": 0.01,
        }.get(
            risk_level,
            0.01,
        )

        leverage = self.dynamic_leverage.calculate(
            balance=account_balance,
            maximum_leverage=150.0,
        )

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
            # Per-strategy floor from config (round-8 autopsy): the
            # candidate layer previously enforced a hardcoded 70 over
            # every strategy, silently voiding the configured floors
            # (62-65 for the reversion ports) and zeroing their trades.
            minimum_confidence=get_min_confidence(
                analysis.get("symbol"),
                base_strategy_name(strategy.get("strategy") or ""),
            ),
        )

        candidate["symbol"] = analysis.get("symbol")

        # Maker-entry verdict (decision.risk.maker_entry): with the
        # geometry set above (candidate entry level), decide whether
        # this entry rests post-only at the level (maker fee) or takes
        # (market). Dampen-only: informational for the execution layer
        # — it never changes execution_ready or the verdict itself.
        # Only meaningful when there is a real entry level.
        if candidate.get("entry"):
            candidate["maker_entry"] = maker_entry_decide(
                candidate.get("side") or "",
                level=candidate["entry"],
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
        # -------------------------------------------------

        trailing_stop = self.trailing.calculate(
            execution_side,
            current_price,
            current_price,
            sl,
            analysis["indicators"]["atr14"],
        )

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

            "break_even": break_even_stop,

            "partial_exit": partial_exit,

            "win_rate": stats["win_rate"],

            "profit_factor": stats["profit_factor"],

            "expectancy": stats["expectancy"],

            "trade": execution_side != "WAIT",

            "account_projection": account_projection,

            "trade_candidate": candidate,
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