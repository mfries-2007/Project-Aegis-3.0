from strategy.breakout import BreakoutStrategy
from strategy.range import RangeStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.fvg import FVGStrategy
from strategy.pullback import PullbackStrategy
from strategy.order_block import OrderBlockStrategy
from strategy.choch import CHOCHStrategy
from strategy.vwap_reversion import VWAPReversionStrategy
from strategy.registry import base_strategy_name, classes_for_symbol
from decision.debug_gate import debug_enabled, maybe_print
from decision import confidence_trace

from config.strategy_config import (
    _paused_strategies,
    get_min_confidence,
    get_regime_multiplier,
    get_symbol_params,
    is_strategy_enabled,
)
from decision.collection_mode import collection_confidence_floor
from decision.collection_mode import economics_relaxed as _collection_collecting


def _regime_conflict_gate_open() -> bool:
    """D9 research knob: lift the regime-conflict ban, ship-default OFF.

    AEGIS_REGIME_CONFLICT_GATE=0 waives ONLY the "Strategy conflicts with
    market regime" ban (a SELL into TRENDING_BULL, a BUY into
    TRENDING_BEAR) so the registered supply-for-frequency counterfactual
    can measure what admitting those signals costs. The TRANSITION ban is
    a separate gate and is NOT touched by this knob; neither is the
    confidence floor, so one knob remains one knob.

    Anything other than an explicit "0"/"false" leaves the gate ON --
    fail-closed to the shipped behaviour, the same convention
    config.strategy_config.FORCE_ALL_STRATEGIES_ENV uses.
    """
    import os

    raw = os.environ.get("AEGIS_REGIME_CONFLICT_GATE", "").strip().lower()
    return raw not in ("0", "false", "off", "open")


def _trace_context(analysis):
    """Indicator snapshot attached to every traced signal.

    Built from the SAME analysis dict the strategy scored itself
    against, so a trace record carries the evidence for the score (ADX
    29.4 → +15 but not +7) rather than the score alone.
    """
    indicators = analysis.get("indicators") or {}
    return {
        "price": analysis.get("price"),
        "trend": analysis.get("trend"),
        "adx14": indicators.get("adx14"),
        "rsi14": indicators.get("rsi14"),
        "atr14": indicators.get("atr14"),
        "macd": indicators.get("macd"),
        "signal": indicators.get("signal"),
    }


class StrategyEngine:

    # Keys a strategy may attach that must survive normalization so the
    # DecisionEngine can prefer structural stops/targets over ATR values.
    STRUCTURAL_KEYS = (
        "structural_sl",
        "structural_tp",
        "invalidation_level",
        # A strategy's PREFERRED entry level for a resting maker limit.
        # Distinct from `entry`: reversion strategies enter at the
        # extreme, so entry == current price and the maker verdict saw
        # distance 0 -> TAKER, always. rest_level is the flush price
        # they are actually willing to wait for.
        "rest_level",
    )

    def __init__(self, symbol=None):

        self.symbol = symbol
        # Which symbol the current self.strategies roster serves. A
        # shared engine (symbol=None at construction — DecisionEngine's
        # instance) FOLLOWS the caller's symbol at evaluate() time:
        # 2026-10-01 round-7 autopsy found every backtest leg running
        # the shared fallback roster because this list was frozen at
        # construction, so the per-symbol classes (and their literal
        # tuning) never traded a single backtest candle. Rebuild on
        # symbol change only; fresh stateless instances keep semantics
        # identical to constructing per symbol.
        self._roster_symbol = symbol

        # Roster (2026-09-20 evidence pass, see decision/strategy_gates.py
        # and Decisions.md): Trend Following (PF 0.38 over 1072 trades) and
        # ATR Squeeze (PF ~0.1 over 42 trades) retired on pre-registered
        # gate violations; MACD Momentum (freqtrade port) and Donchian
        # Breakout (turtle-system port) added as replacements.
        # Squeeze Breakout (Bollinger compression port) and ADX Pullback
        # (Wilder ADX continuation port) added 2026-09-21 as research
        # candidates; they answer to the same pre-registered gates.
        #
        # Literal per-symbol classes (operator spec, 2026-09-27): for a
        # known symbol the engine lists strategy/btc/*.py or
        # strategy/eth/*.py subclasses — that symbol's own tuning and
        # names, no config mould indirection. The registry's class list
        # mirrors each symbol's roster file. Shared classes remain for
        # symbol=None (decision_engine's shared instance rotates symbols
        # at evaluate() time; backtests over unknown baskets).
        if symbol:
            self.strategies = classes_for_symbol(symbol)
        else:
            self.strategies = classes_for_symbol(None)

        self.apply_params(symbol)

    def apply_params(self, symbol):
        """Per-symbol moulding (config/strategy_config.get_symbol_params).

        Instance-level overrides only — the strategy code stays shared,
        the symbol gets its own tuning. Called at construction (when a
        symbol is known) and again at evaluate() with the resolved
        symbol, so one shared engine moulds correctly as the rotation
        scanner alternates symbols. Only keys that exist as class
        attributes are applied (a typo changes nothing), and previous
        overrides are restored to class defaults first so tuning never
        leaks from one symbol to the next. Idempotent.
        """
        for strategy, attr, default in getattr(self, "_moulded", []):
            setattr(strategy, attr, default)
        self._moulded = []
        for strategy in self.strategies:
            # Key by the SHARED base name, not the per-symbol name.
            # strategy.name is "BTC RSI Reversion"; the params blocks
            # are written in base names ("RSI Reversion") to match
            # every other gate lookup in this file. Using strategy.name
            # here made moulding a silent no-op for every per-symbol
            # subclass — the same keying bug round-8 fixed for the
            # enabled/min_confidence tables, left unfixed for params.
            for param, value in (
                get_symbol_params(symbol).get(
                    base_strategy_name(strategy.name), {}
                ).items()
            ):
                if not hasattr(type(strategy), param):
                    continue
                setattr(strategy, param, value)
                self._moulded.append(
                    (strategy, param, getattr(type(strategy), param))
                )

    @staticmethod
    def _apply_dampen(normalized, label, multiplier, tag):
        """Record + apply one dampen-only learning-layer multiplier.

        Single owner of the clamp/rescale/reason-tag pattern shared by
        the ML, regime-evidence, and decay layers. Multipliers < 1.0
        lower confidence (clamped to the roster's 95 ceiling) and append
        `tag` to the reason; 1.0 records an audit no-op.
        """
        normalized[f"{label}_multiplier"] = multiplier
        if multiplier is not None and multiplier < 1.0:
            normalized["confidence"] = max(
                0,
                min(int(round(normalized["confidence"] * multiplier)), 95),
            )
            normalized["reason"] = f"{normalized['reason']} | {tag}"
        return normalized

    def evaluate(self, analysis, symbol=None):

        results = []
        candidates = []
        regime = str(analysis.get("regime", "")).upper()
        # The caller's symbol wins: one shared engine instance rotates
        # across symbols (always-on scanner, backtests), so the symbol
        # baked in at construction may be stale by the time evaluate()
        # runs. The roster gate below keys off THIS value.
        symbol = symbol or self.symbol or analysis.get("symbol")
        # Roster follows the resolved symbol (see __init__ comment).
        if (symbol or None) != (self._roster_symbol or None):
            self.strategies = classes_for_symbol(symbol)
            self._roster_symbol = symbol or None
        # trade_mode is stamped onto analysis before decide() runs — the
        # mode-scoped roster (round-5: MACD off BTC swing, OB/LS off ETH
        # scalp) keys off it.
        trade_mode = analysis.get("trade_mode")
        self.apply_params(symbol)

        # Resolve the nightly-memory pause set ONCE for the whole sweep
        # (2026-10-02). is_strategy_enabled() stats memory.json to build
        # it, and calling it per strategy meant ~13 stats per candle -
        # 21,986 filesystem calls in a 3000-candle slice, ~3.8 s of a
        # 61 s run, each stat ~0.17 ms behind Windows Defender. The 13
        # reads land nanoseconds apart and the mtime cache returns the
        # same set for all of them, so this changes nothing except how
        # many times the filesystem is asked.
        paused_strategies = _paused_strategies()

        for strategy in self.strategies:

            name = strategy.name
            # Gates (roster, confidence floors, regime weights, evidence,
            # decay) are keyed by the SHARED strategy names; per-symbol
            # classes translate through the registry (one owner).
            gate_name = base_strategy_name(name)

            # Config layer decides whether this strategy runs at all.
            if not is_strategy_enabled(
                symbol, gate_name, trade_mode, paused=paused_strategies
            ):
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

            # Captured BEFORE the regime multiplier so the trace can tell the
            # scorer's own total apart from what the weighting did to it.
            raw_confidence = normalized["confidence"]
            confidence_parts = result.get("confidence_parts")
            # Resolved for EVERY signal, not only the valid ones: the
            # floor is the number being calibrated, so a trace that only
            # carried it on survivors would be unable to answer "how many
            # signals did this floor reject, and by how much".
            # Collection-aware floor. This is the gate that actually
            # binds: measured confidences run 34-51 against floors of
            # 70-75, so under collection mode every candidate died here
            # and the widened economic gates downstream never got to
            # matter. Routed through collection_mode so there is ONE
            # place that decides the floor, rather than this module and
            # decision_engine disagreeing.
            threshold = collection_confidence_floor(symbol, gate_name)

            side = normalized["side"]
            aligned = not (
                (regime == "TRENDING_BULL" and side == "SELL")
                or (regime == "TRENDING_BEAR" and side == "BUY")
            )
            normalized["regime_aligned"] = aligned
            # COLLECTION MODE collects regime-conflicting and
            # transition-regime signals. The label is "which barrier was
            # touched first" (learning/triple_barrier.py) -- purely a
            # function of the price path and the two bracket levels,
            # and completely independent of regime. So a SELL fired into
            # a bull trend is still a perfectly well-defined labelled
            # example, and a NEGATIVE one: it is precisely the case
            # meta-labelling exists to learn to reject.
            #
            # I previously claimed collecting these would "poison the
            # labels". That was wrong. What would poison a label is a
            # trade with no usable barrier geometry, because then
            # "which barrier first" is undefined -- so that is the only
            # thing still gated below.
            collecting = _collection_collecting()
            if not aligned and not collecting and not (
                _regime_conflict_gate_open()
            ):
                normalized["valid"] = False
                normalized["reason"] = (
                    "Strategy conflicts with market regime"
                )
            elif not aligned:
                # Either collection mode admitted it, or the D9 counter-
                # factual knob lifted the ban. Both cases mark the same
                # fact -- the signal traded DESPITE its regime -- so the
                # multiplier below must not charge a second time for the
                # decision that was just overridden (the double-charge
                # measured in tools/collection_uplift.py).
                normalized["collection_regime_conflict"] = True
            # TRANSITION ban (approved strategy update): no strategy
            # trades a transition print. 6/8 old-scalp losses fired
            # here; dampener was insufficient, gate is explicit.
            if regime == "TRANSITION" and not collecting:
                normalized["valid"] = False
                normalized["reason"] = (
                    "TRANSITION regime blocked (fee/edge gate)"
                )
                normalized["regime_aligned"] = False
            elif regime == "TRANSITION":
                normalized["collection_transition"] = True

            # The label gate that is NOT waived: a candidate with no
            # stop or no target has no barrier, so it cannot be labelled
            # at all. Collecting it would add rows that teach nothing.
            if collecting:
                has_geometry = (
                    normalized.get("stop_loss") is not None
                    and normalized.get("take_profit") is not None
                )
                if not has_geometry:
                    normalized["valid"] = False
                    normalized["reason"] = (
                        "no barrier geometry -- label undefined"
                    )

            # -------------------------------------------------
            # REGIME-ADAPTIVE WEIGHTING
            #
            # Trend/pullback/order-block setups are favoured in
            # directional regimes; range/liquidity setups are
            # favoured when the market is ranging.
            # -------------------------------------------------

            multiplier = get_regime_multiplier(regime, gate_name)

            # A signal whose regime-alignment (or TRANSITION) ban was
            # WAIVED above must not then be penalised by the regime
            # multiplier for that very misalignment. The multiplier
            # exists to encode "this strategy is favoured in this
            # regime" -- applying it to a signal admitted specifically
            # DESPITE the regime is a second charge for one decision,
            # and it is what made collection mode lose trades instead
            # of gaining them.
            #
            # Measured (tools/collection_uplift.py, 6 symbols x 2
            # modes, frozen 400-bar snapshot): with the multiplier
            # applied, collection mode turned 2 strategy_valid pairs
            # into 0 and dragged confidence 56 -> 48, because SOLUSD's
            # counter-trend signals cleared the relaxed alignment check
            # and were then multiplied down below the floor they had
            # just been permitted to meet. The gate was open on paper
            # and shut in practice.
            #
            # Only the WAIVED signals are neutralised. A natively
            # aligned signal still carries its regime preference -- that
            # one is a genuine quality signal about the strategy, not a
            # re-tax on a ban we chose to lift.
            if normalized.get("collection_regime_conflict") or (
                normalized.get("collection_transition")
            ):
                normalized["regime_multiplier_waived"] = True
                multiplier = 1.0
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

            # Learning-layer guardrail: the learned dampening layers
            # combined (ML + regime evidence + decay) can never halve a
            # candidate's post-regime-multiplier confidence — a halving
            # is the strongest statement small-sample evidence can make,
            # never a veto (that is the gates' job). Boundary: this
            # floor bounds the LEARNED stack at this layer only. The
            # correlation tax (decision/risk/correlation_tax.py) sits
            # deliberately OUTSIDE it — it is a fixed constant, not a
            # small-sample learned multiplier — applied downstream on
            # the blended decision confidence, where verdict-band
            # demotion remains possible by design.
            pre_learning_confidence = normalized["confidence"]
            normalized["pre_learning_confidence"] = pre_learning_confidence

            if normalized["valid"]:
                try:
                    from decision.confidence_ai import evaluate_confidence

                    ml_multiplier = evaluate_confidence(
                        {**analysis, "strategy": gate_name,
                         "side": normalized["side"],
                         "confidence": normalized["confidence"]}
                    )
                    self._apply_dampen(
                        normalized, "ml", ml_multiplier,
                        f"ML x{ml_multiplier:.2f}",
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
                        gate_name, regime or "unknown", symbol or "unknown"
                    )
                    self._apply_dampen(
                        normalized, "evidence", evidence_multiplier,
                        f"EV x{evidence_multiplier:.2f} ({evidence_reason})",
                    )
                except Exception:  # noqa: BLE001 - evidence never blocks
                    normalized["evidence_multiplier"] = 1.0

            # -------------------------------------------------
            # STRATEGY DECAY (dampen-only)
            #
            # The decay monitor's rolling per-cell verdicts: a cell
            # whose recent slice lost money while its older slice won
            # (FADING) or whose recent expectancy halved (WATCH)
            # lowers new candidates in that cell. Same philosophy as
            # the layers above; see decision/decay_gate.py.
            # -------------------------------------------------

            if normalized["valid"]:
                try:
                    from decision.decay_gate import evaluate as decay_evaluate

                    decay_multiplier, decay_reason = decay_evaluate(
                        gate_name, regime or "unknown", symbol or "unknown"
                    )
                    self._apply_dampen(
                        normalized, "decay", decay_multiplier,
                        f"DECAY x{decay_multiplier:.2f} ({decay_reason})",
                    )
                except Exception:  # noqa: BLE001 - decay never blocks
                    normalized["decay_multiplier"] = 1.0

            # Combined learning-layer floor (see guardrail above).
            floor = int(round(pre_learning_confidence * 0.5))
            if 0 < pre_learning_confidence and (
                normalized["confidence"] < floor
            ):
                normalized["confidence"] = floor

            results.append(normalized)

            # Per-stage confidence trace (2026-10-02). One record per
            # signal that actually fired a side — i.e. every candidate
            # and every threshold rejection — so the funnel's counts and
            # the score's composition can be reconciled. Disabled by
            # default: record() costs one env read.
            if confidence_trace.enabled():
                try:
                    confidence_trace.record(
                        confidence_trace.build_entry(
                            normalized=normalized,
                            strategy_name=name,
                            gate_name=gate_name,
                            symbol=symbol,
                            trade_mode=trade_mode,
                            regime=regime,
                            raw_confidence=raw_confidence,
                            threshold=threshold,
                            parts=confidence_parts,
                            context=_trace_context(analysis),
                        )
                    )
                except Exception:  # noqa: BLE001 - tracing never blocks
                    pass

            if normalized["valid"]:
                candidates.append(normalized)

                # -------------------------------------------------
                # ML ADVISORY JOURNAL (the end-to-end link)
                # -------------------------------------------------
                #
                # `learning/advisor.record_advice` had NO production
                # caller. It advises on one candidate and appends the
                # answer to data/learning/advisories.jsonl so it can be
                # audited later against what actually happened. With
                # nothing calling it, the file stayed empty: the model
                # was never consulted on a live candidate, and the
                # analogue lookup never received new material to match
                # against. Every function in learning/advisor.py was
                # reachable only from tools/ and tests.
                #
                # The symbol is an ARGUMENT to evaluate(), not a key of
                # `analysis` -- one shared engine rotates across symbols.
                # Copying `analysis` alone journals symbol=null on every
                # row, and a null symbol matches no historical trade, so
                # every recorded answer silently degrades to the loosest
                # basis available. It is set explicitly here for that
                # reason, and a regression guard pins the literal.
                #
                # Never allowed to raise: a trading path must not fail
                # because an advisory could not be recorded. The advisor
                # already swallows its own failures; this guards the
                # import and the call itself.
                #
                # Cost: the advisor caches its record store (30s, keyed on
                # the store's signature) precisely because this runs once
                # per candidate per bar. See learning/advisor.py
                # "Record cache -- this runs inside the candidate loop".
                ml_candidate = dict(normalized)
                ml_candidate["symbol"] = symbol
                # Same trap as the symbol, one field over: the regime is
                # known here (`regime` above resolves it off analysis)
                # but is not a key of the normalised candidate, so
                # journalling the candidate alone records regime=null and
                # every advisory is silently regime-blind. `advise()`
                # conditions its analogue lookup on regime, so this is
                # the difference between a matched row and the loosest
                # available basis.
                ml_candidate["regime"] = analysis.get("regime")
                try:
                    from learning.advisor import record_advice

                    record_advice(ml_candidate)
                except Exception:  # noqa: BLE001 - advisory never blocks
                    pass

        # -------------------------------------------------
        # DEBUG (gated: backtests keep the evidence trail; live ticks
        # print nothing unless AEGIS_DEBUG=1 — was 26 MB/day of stdout)
        # -------------------------------------------------

        p = maybe_print(
            debug_enabled(bool(analysis.get("backtest")))
        )

        p(
            "\n========== STRATEGY ANALYSIS =========="
        )

        for result in results:

            p(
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

            p("SELECTED: NONE")
            p(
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

                p(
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

        p(
            f'SELECTED: '
            f'{selected.get("strategy", "None")} '
            f'{selected.get("side")} '
            f'({selected.get("confidence", 0)})'
        )

        p(
            "========================================\n"
        )

        selected["strategies"] = results
        selected["candidates"] = candidates

        selected["conflict"] = selected.get(
            "conflict",
            bool(buy_candidates and sell_candidates),
        )

        return selected