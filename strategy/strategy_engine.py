from strategy.breakout import BreakoutStrategy
from strategy.range import RangeStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.fvg import FVGStrategy
from strategy.pullback import PullbackStrategy
from strategy.order_block import OrderBlockStrategy
from strategy.choch import CHOCHStrategy
from strategy.vwap_reversion import VWAPReversionStrategy
from strategy.macd_momentum import MACDMomentumStrategy
from strategy.donchian_breakout import DonchianBreakoutStrategy

from config.strategy_config import (
    get_min_confidence,
    get_regime_multiplier,
    is_strategy_enabled,
)


class StrategyEngine:

    # Keys a strategy may attach that must survive normalization so the
    # DecisionEngine can prefer structural stops/targets over ATR values.
    STRUCTURAL_KEYS = (
        "structural_sl",
        "structural_tp",
        "invalidation_level",
    )

    def __init__(self, symbol=None):

        self.symbol = symbol

        # Roster (2026-09-20 evidence pass, see decision/strategy_gates.py
        # and Decisions.md): Trend Following (PF 0.38 over 1072 trades) and
        # ATR Squeeze (PF ~0.1 over 42 trades) retired on pre-registered
        # gate violations; MACD Momentum (freqtrade port) and Donchian
        # Breakout (turtle-system port) added as replacements.
        self.strategies = [
            MACDMomentumStrategy(),
            DonchianBreakoutStrategy(),
            BreakoutStrategy(),
            RangeStrategy(),
            LiquiditySweepStrategy(),
            FVGStrategy(),
            PullbackStrategy(),
            OrderBlockStrategy(),
            CHOCHStrategy(),
            VWAPReversionStrategy(),
        ]

    def evaluate(self, analysis):

        results = []
        candidates = []
        regime = str(analysis.get("regime", "")).upper()
        symbol = self.symbol or analysis.get("symbol")

        for strategy in self.strategies:

            name = strategy.name

            # Config layer decides whether this strategy runs at all.
            if not is_strategy_enabled(symbol, name):
                continue

            result = strategy.evaluate(analysis)

            normalized = {
                "strategy": result.get(
                    "strategy",
                    name,
                ),
                "valid": result.get(
                    "valid",
                    False,
                ),
                "side": result.get(
                    "side",
                    None,
                ),
                "confidence": result.get(
                    "confidence",
                    0,
                ),
                "reason": result.get(
                    "reason",
                    "",
                ),
            }

            # Preserve structural stop/target information.
            for key in self.STRUCTURAL_KEYS:
                if key in result:
                    normalized[key] = result[key]

            side = normalized["side"]
            aligned = not (
                (regime == "TRENDING_BULL" and side == "SELL")
                or (regime == "TRENDING_BEAR" and side == "BUY")
            )
            normalized["regime_aligned"] = aligned
            if not aligned:
                normalized["valid"] = False
                normalized["reason"] = (
                    "Strategy conflicts with market regime"
                )
            # TRANSITION ban (approved strategy update): no strategy
            # trades a transition print. 6/8 old-scalp losses fired
            # here; dampener was insufficient, gate is explicit.
            if regime == "TRANSITION":
                normalized["valid"] = False
                normalized["reason"] = (
                    "TRANSITION regime blocked (fee/edge gate)"
                )
                normalized["regime_aligned"] = False

            # -------------------------------------------------
            # REGIME-ADAPTIVE WEIGHTING
            #
            # Trend/pullback/order-block setups are favoured in
            # directional regimes; range/liquidity setups are
            # favoured when the market is ranging.
            # -------------------------------------------------

            multiplier = get_regime_multiplier(regime, name)
            normalized["regime_multiplier"] = multiplier

            if normalized["valid"] and multiplier != 1.0:

                adjusted = int(
                    round(normalized["confidence"] * multiplier)
                )

                normalized["confidence"] = max(
                    0,
                    min(adjusted, 95),
                )

            # -------------------------------------------------
            # PER-STRATEGY CONFIDENCE GATE
            # -------------------------------------------------

            if normalized["valid"]:

                threshold = get_min_confidence(symbol, name)

                if normalized["confidence"] < threshold:

                    normalized["valid"] = False
                    normalized["reason"] = (
                        "Below configured confidence threshold"
                    )

            # -------------------------------------------------
            # ML CONFIDENCE LAYER (dampen-only)
            #
            # The shipped P(profitable) model may LOWER a candidate's
            # confidence — never raise it, never create one. It is
            # evidence AGAINST a candidate far sooner than it is
            # trustworthy evidence FOR one. Capped by the drift
            # monitor; 1.0 (no-op) until the trainer's ship gate
            # passes on real data. See decision/confidence_ai.py.
            # -------------------------------------------------

            # Learning-layer guardrail: both dampening layers combined
            # (ML + regime evidence) can never halve a candidate's
            # post-regime-multiplier confidence — a halving is the
            # strongest statement the learning layers can make, never a
            # veto (that is the gates' job).
            pre_learning_confidence = normalized["confidence"]
            normalized["pre_learning_confidence"] = pre_learning_confidence

            if normalized["valid"]:
                try:
                    from decision.confidence_ai import evaluate_confidence

                    ml_multiplier = evaluate_confidence(
                        {**analysis, "strategy": name,
                         "side": normalized["side"],
                         "confidence": normalized["confidence"]}
                    )
                    normalized["ml_multiplier"] = ml_multiplier
                    if ml_multiplier < 1.0:
                        normalized["confidence"] = max(
                            0,
                            min(
                                int(
                                    round(
                                        normalized["confidence"]
                                        * ml_multiplier
                                    )
                                ),
                                95,
                            ),
                        )
                        normalized["reason"] = (
                            f"{normalized['reason']} | ML x{ml_multiplier:.2f}"
                        )
                except Exception:  # noqa: BLE001 - ML never blocks a trade
                    normalized["ml_multiplier"] = 1.0

            # -------------------------------------------------
            # REGIME-CONDITIONED EVIDENCE (dampen-only)
            #
            # The nightly strategy|regime evidence table may LOWER a
            # candidate whose own cell (>= 30 trades) is losing — the
            # "this strategy loses HERE" layer. Boosts stay in the
            # human-maintained REGIME_MULTIPLIERS table above; evidence
            # with small samples earns no multiplier at all.
            # -------------------------------------------------

            if normalized["valid"]:
                try:
                    from decision.regime_evidence import evaluate

                    evidence_multiplier, evidence_reason = evaluate(
                        name, regime or "unknown"
                    )
                    normalized["evidence_multiplier"] = evidence_multiplier
                    if evidence_multiplier < 1.0:
                        normalized["confidence"] = max(
                            0,
                            min(
                                int(
                                    round(
                                        normalized["confidence"]
                                        * evidence_multiplier
                                    )
                                ),
                                95,
                            ),
                        )
                        normalized["reason"] = (
                            f"{normalized['reason']} | EV x"
                            f"{evidence_multiplier:.2f} ({evidence_reason})"
                        )
                except Exception:  # noqa: BLE001 - evidence never blocks
                    normalized["evidence_multiplier"] = 1.0

            # Combined learning-layer floor (see guardrail above).
            floor = int(round(pre_learning_confidence * 0.5))
            if 0 < pre_learning_confidence and (
                normalized["confidence"] < floor
            ):
                normalized["confidence"] = floor

            results.append(normalized)

            if normalized["valid"]:
                candidates.append(normalized)

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        print(
            "\n========== STRATEGY ANALYSIS =========="
        )

        for result in results:

            print(
                f'{result["strategy"]}: '
                f'{"VALID" if result["valid"] else "INVALID"} '
                f'| Side: {result["side"]} '
                f'| Confidence: {result["confidence"]} '
                f'| {result["reason"]}'
            )

        # -------------------------------------------------
        # NO CANDIDATES
        # -------------------------------------------------

        if not candidates:

            print("SELECTED: NONE")
            print(
                "========================================\n"
            )

            return {

                "valid": False,
                "strategy": "None",
                "side": None,
                "confidence": 0,
                "reason": "No strategy matched",
                "strategies": results,
                "candidates": [],
                "conflict": False,

            }

        # -------------------------------------------------
        # SEPARATE DIRECTIONS
        # -------------------------------------------------

        buy_candidates = [
            candidate
            for candidate in candidates
            if candidate.get("side") == "BUY"
        ]

        sell_candidates = [
            candidate
            for candidate in candidates
            if candidate.get("side") == "SELL"
        ]

        # -------------------------------------------------
        # DIRECTIONAL CONFLICT
        # -------------------------------------------------

        if buy_candidates and sell_candidates:

            best_buy = max(
                buy_candidates,
                key=lambda x: x.get("confidence", 0),
            )

            best_sell = max(
                sell_candidates,
                key=lambda x: x.get("confidence", 0),
            )

            buy_confidence = best_buy.get(
                "confidence",
                0,
            )

            sell_confidence = best_sell.get(
                "confidence",
                0,
            )

            confidence_gap = abs(
                buy_confidence
                - sell_confidence
            )

            # -------------------------------------------------
            # STRONG CLEAR WINNER
            # -------------------------------------------------

            if confidence_gap >= 15:

                if buy_confidence > sell_confidence:

                    selected = best_buy

                else:

                    selected = best_sell

            # -------------------------------------------------
            # CLOSE CONFLICT
            #
            # Instead of destroying the strategy candidate,
            # retain the stronger setup but mark the conflict.
            # The downstream confluence/filter/verdict layers
            # remain responsible for rejecting unsafe trades.
            # -------------------------------------------------

            else:

                if buy_confidence >= sell_confidence:

                    selected = best_buy

                else:

                    selected = best_sell

                selected = dict(selected)

                selected["conflict"] = True

                selected["conflict_reason"] = (
                    f'BUY {buy_confidence} vs '
                    f'SELL {sell_confidence}'
                )

                selected["reason"] = (
                    f'{selected.get("reason", "")} '
                    f'| Strategy conflict: '
                    f'BUY {buy_confidence} vs '
                    f'SELL {sell_confidence}'
                )

                print(
                    "CONFLICT: BUY and SELL strategies "
                    "are close"
                )

        else:

            # -------------------------------------------------
            # SINGLE DIRECTION
            # -------------------------------------------------

            selected = max(
                candidates,
                key=lambda x: x.get(
                    "confidence",
                    0,
                ),
            )

        # -------------------------------------------------
        # FINAL RESULT
        # -------------------------------------------------

        print(
            f'SELECTED: '
            f'{selected.get("strategy", "None")} '
            f'{selected.get("side")} '
            f'({selected.get("confidence", 0)})'
        )

        print(
            "========================================\n"
        )

        selected["strategies"] = results
        selected["candidates"] = candidates

        selected["conflict"] = selected.get(
            "conflict",
            bool(buy_candidates and sell_candidates),
        )

        return selected