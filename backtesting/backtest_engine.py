"""
AEGIS Historical Backtesting Engine
"""

from copy import deepcopy

import numpy as np
import os
import sys
import time

from config.instruments import (
    LEG_ENTRY,
    LEG_EXIT,
    TAKER_FEE_WITH_GST,
    fee_rate as instrument_fee_rate,
    lot_size as instrument_lot_size,
)
from backtesting.cost_model import MAKER, TAKER, CostModel, cost_model_for_leg
from decision.exit_policy import ExitPolicy
from indicators import numpy_engine
from indicators.series_engine import SeriesCalculator
from operator import itemgetter

# ---------------------------------------------------------------
# Lookback window per candle.
#
# The live app analyzes a bounded recent buffer, not the whole
# history; the backtest now does the same. The structural detectors
# and 50-period indicators look back at most a few hundred candles,
# so a 1500-candle window preserves decisions while making per-
# candle work constant instead of growing with the archive — the
# change that lets 86k-candle runs fit in 8GB of RAM.
# ---------------------------------------------------------------

LOOKBACK_CANDLES = 1500

# Fraction of wall time that must be CPU before a chunk is called
# starved. This engine is single-threaded and CPU-bound, so the
# number is high when the machine is ours and collapses when it is
# not.
#
# CALIBRATED BY MEASUREMENT, not by intuition (12,000-candle BTC SWING
# leg, chunk at candle 10,000, this 4-core box):
#
#   uncontended                       81% cpu    not starved
#   3 CPU competitors (4 procs/4      79% cpu    not starved -- and
#    cores)                                       correctly so: with a
#                                               core each, nobody is
#                                               starved. A wall clock
#                                               would call this slow
#                                               when it is not.
#   10 CPU competitors (11 procs/     15% cpu    STARVED
#    4 cores)                        51.0 ms/candle vs 5.2 clean
#
# That gap is the point: contention that does not starve you costs
# nothing, and contention that does is reported in the leg's own log.
# The earlier note here claimed an uncontended 96-100%; it is not --
# GC, logging and page faults take the rest.
#
# 0.70 sits between the measured 79% (quiet) and 15% (starved), with
# room on both sides. It is deliberately far from both so ordinary
# jitter cannot flip it.
STARVED_CPU_RATIO = 0.70

# How often the loop hands the CPU back to the scheduler. Cheap
# (~1 us) and it stops the engine from being a maximally rude
# neighbour on a machine it is already sharing.
YIELD_EVERY = 2000


def _slim_decision(decision):
    """Per-candle decision snapshot without the heavyweight payload.

    The full decision embeds ``analysis``, which carries the whole
    candle list and every detector output. Keeping references to that
    (and deep-copying it) per candle is what grew memory to a
    MemoryError on long archives. Every consumer of the stored
    snapshots reads scalars or small lists (side, market_state,
    entry/stop_loss, strategies[]), so copying the mapping minus
    ``analysis`` preserves all of them at a fraction of the size.
    """
    if not isinstance(decision, dict):
        return decision
    return {
        key: value
        for key, value in decision.items()
        if key != "analysis"
    }



def _regime_label(market_state):
    """Normalize the decision's market_state ("EXPANSION", ...) or fall
    back to the raw analysis regime label."""
    state = market_state.get("state") if isinstance(market_state, dict) else market_state
    return str(state).upper() if state else None


def _entry_factors(indicators, decision):
    """Per-trade market factors at entry — the compact feature row that
    lets learning models and humans explain each backtest trade."""
    ind = indicators if isinstance(indicators, dict) else {}

    def _num(value):
        try:
            return round(float(value), 6)
        except (TypeError, ValueError):
            return None

    # Verdict confirmation stamps (trigger/volume/mtf): carried from
    # the candidate so the export can separate the paper-accrual
    # tier's "75+ AND trigger-confirmed" sub-band from plain 75+
    # (2026-09-27 pre-registered question). Boolean, not _num.
    confirmations = (
        (decision.get("trade_candidate") or {}).get("confirmations")
        or {}
    )

    return {
        "rsi14": _num(ind.get("rsi14")),
        "atr14": _num(ind.get("atr14")),
        "ema20": _num(ind.get("ema20")),
        "ema50": _num(ind.get("ema50")),
        "macd": _num(
            ind.get("macd", {}).get("macd")
            if isinstance(ind.get("macd"), dict)
            else ind.get("macd")
        ),
        "confidence": _num(decision.get("confidence")),
        "risk_score": _num(decision.get("risk_score")),
        "entry": _num(decision.get("entry")),
        "stop_loss": _num(decision.get("stop_loss")),
        "take_profit": _num(decision.get("take_profit")),
        "trigger_confirmed": bool(confirmations.get("trigger")),
        "volume_confirmed": bool(confirmations.get("volume")),
        "mtf_confirmed": bool(confirmations.get("mtf")),
    }


class BacktestEngine:

    # ---------------------------------------------------------
    # Configuration
    #
    # Lot sizes and fees come from config/instruments.py — the
    # verified single source of truth (BTCUSD 1 lot = 0.001 BTC,
    # ETHUSD 1 lot = 0.01 ETH; taker 0.05% + 18% GST = 0.059%).
    # ---------------------------------------------------------

    DEFAULT_FEE_RATE = TAKER_FEE_WITH_GST

    # ---------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------

    def __init__(
        self,
        analysis_service,
        fee_rate=None,
        cost_model=None,
        exit_policy=None,
    ):
        self.analysis = analysis_service

        if fee_rate is None:
            fee_rate = self.DEFAULT_FEE_RATE

        self.fee_rate = float(fee_rate)

        # Per-leg maker/taker cost model (2026-10-02). None means
        # "resolve from the environment per run()" — the default is
        # taker/taker, which is what every export before this existed
        # measured. Passing None here and leaving the env unset is
        # therefore the exact historical behaviour, not an
        # approximation of it.
        self.cost_model = cost_model

        # Exit policy (2026-10-02). None resolves from AEGIS_EXIT_MODEL
        # at run() time; the default is BINARY, which is bit-identical
        # to the inlined _check_exit this replaced.
        self.exit_policy = exit_policy

        # Per-run 5m/15m aggregation tables (see _aggregate_candles);
        # rebuilt at the start of every run().
        self._agg_tables = {}

    # ---------------------------------------------------------
    # Lot Size (per-symbol, from the instrument spec)
    # ---------------------------------------------------------

    def _lot_size(
        self,
        symbol,
    ):
        size = instrument_lot_size(symbol)

        if not size:

            return 0

        return float(
            size
        )

    # ---------------------------------------------------------
    # Convert lots to BTC quantity
    # ---------------------------------------------------------

    def _lots_to_quantity(
        self,
        symbol,
        lots,
    ):
        lot_size = self._lot_size(
            symbol
        )

        return (
            float(lots)
            * lot_size
        )

    # ---------------------------------------------------------
    # Normalize lots
    # ---------------------------------------------------------

    def _normalize_lots(
        self,
        lots,
    ):
        try:
            lots = float(lots)
        except (
            TypeError,
            ValueError,
        ):
            return 0

        if lots <= 0:
            return 0

        return max(
            1,
            int(lots),
        )

    # ---------------------------------------------------------
    # Aggregate lower timeframe candles
    # ---------------------------------------------------------

    def _build_agg_tables(self, candles, minutes):
        """Bucket boundaries + every complete bucket's dict over the
        whole sorted archive — built once per run, read per candle."""

        interval = minutes * 60
        count = len(candles)

        times = np.fromiter(
            (int(c["time"]) for c in candles), dtype=np.int64, count=count
        )
        bucket_times = (times // interval) * interval

        # Bucket boundaries: contiguous equal bucket ids collapse.
        change = np.flatnonzero(np.diff(bucket_times)) + 1
        starts = np.concatenate(([0], change)).astype(np.int64)
        ends = np.concatenate((change, [count])).astype(np.int64)

        highs = np.fromiter(
            (c["high"] for c in candles), dtype=float, count=count
        )
        lows = np.fromiter(
            (c["low"] for c in candles), dtype=float, count=count
        )
        volumes = np.fromiter(
            (c.get("volume", 0) for c in candles), dtype=float, count=count
        )

        bucket_dicts = [
            {
                "time": int(bucket_times[s]),
                "open": candles[s]["open"],
                "high": float(highs[s:e].max()),
                "low": float(lows[s:e].min()),
                "close": candles[e - 1]["close"],
                "volume": float(volumes[s:e].sum()),
            }
            for s, e in zip(starts.tolist(), ends.tolist())
        ]
        return starts, ends, bucket_dicts

    def _aggregate_candles(self, candles, minutes, start, end):
        """Aggregated `minutes`-bucket candles for the archive slice
        [start, end) — the engine's visible window.

        Replaces the (start_index, minutes) memo, which was wrong on
        both sides: during warm-up the key is constant while the window
        grows (stale aggregations for ~1400 candles — caught by the
        pipeline A/B), and once the lookback saturates the key changes
        every candle (rebuilt everything, 57s of a 146s run).

        Now: per-run precompute holds every COMPLETE bucket's dict;
        per candle this reuses shared dicts for interior buckets and
        rebuilds only the (at most two) window-truncated edge buckets.
        Output is identical to aggregating the visible slice directly.
        Bucket dicts are never mutated downstream (verified), so
        sharing them across candles is safe.
        """
        tables = self._agg_tables.get(minutes)
        if tables is None:
            tables = self._build_agg_tables(candles, minutes)
            self._agg_tables[minutes] = tables
        starts, ends, bucket_dicts = tables

        # Buckets intersecting [start, end): first bucket with
        # end > start, last bucket with start_of_bucket < end.
        lo = int(np.searchsorted(ends, start, side="right"))
        hi = int(np.searchsorted(starts, end, side="left")) - 1
        if lo > hi:
            return []

        aggregated = []
        for k in range(lo, hi + 1):
            s = int(starts[k])
            e = int(ends[k])
            if s >= start and e <= end:
                aggregated.append(bucket_dicts[k])
            else:
                # Edge bucket truncated by the window: recompute from
                # the visible members only (same math as aggregating
                # the slice directly; bucket id is timestamp-derived,
                # so `time` matches the complete bucket's).
                cs = max(s, start)
                ce = min(e, end)
                aggregated.append(
                    {
                        "time": bucket_dicts[k]["time"],
                        "open": candles[cs]["open"],
                        "high": max(
                            c["high"] for c in candles[cs:ce]
                        ),
                        "low": min(c["low"] for c in candles[cs:ce]),
                        "close": candles[ce - 1]["close"],
                        "volume": float(
                            sum(
                                (c.get("volume", 0) or 0)
                                for c in candles[cs:ce]
                            )
                        ),
                    }
                )
        return aggregated

    # ---------------------------------------------------------
    # Check historical TP / SL
    # ---------------------------------------------------------

    def _check_exit(
        self,
        position,
        candle,
    ):
        """Exit verdict for one candle.

        Delegates to decision.exit_policy.ExitPolicy, which is the SAME
        object the decision engine's trailing/break-even/partial levels
        come from. Before that extraction this was an inlined
        SL-or-TP block, so the backtest measured a position management
        style the live paper path never used.

        Under AEGIS_EXIT_MODEL=binary (the default) the policy is
        verified identical to the old block over 20k randomised
        geometries (tests/test_exit_policy.py), including the
        both-touched-choose-the-stop branch. ``managed`` adds trailing,
        break-even and the partial ladder; it is off by default because
        nine rounds of evidence were collected under binary exits.
        """
        if position is None:
            return None

        verdict = self._policy().evaluate(
            side=position["side"],
            entry=position["entry"],
            stop_loss=position["stop_loss"],
            take_profit=position["take_profit"],
            high=candle["high"],
            low=candle["low"],
            close=candle.get("close"),
            atr=self._position_atr(position, candle),
            current_stop=position.get("current_stop", position["stop_loss"]),
            partials_taken=int(position.get("partials_taken", 0) or 0),
        )

        # Managed stop improvement: carry it forward so the NEXT
        # candle is evaluated against the tightened stop. Binary never
        # sets new_stop, so this is a no-op there.
        if verdict.get("new_stop") is not None:
            position["current_stop"] = verdict["new_stop"]

        if verdict["exit"] is None:
            return None

        return {
            "exit": verdict["exit"],
            "reason": verdict["reason"],
            # close_fraction / remaining are 1.0 / 0.0 under binary and
            # on a managed full exit. They travel with the verdict so a
            # managed partial does not need a second return channel.
            "close_fraction": verdict["close_fraction"],
            "remaining": verdict["remaining"],
            "partials_taken": verdict["partials_taken"],
        }

    def _position_atr(self, position, candle):
        """ATR for a managed position's trailing stop.

        Read from the decision that opened the position (already on the
        position as entry_factors). The engine deliberately does NOT
        recompute indicators here: the trail must use the ATR the
        strategy saw at entry, not a value that drifts as the run
        continues, or "managed" would silently mean "managed by a
        different number each candle".
        """
        factors = position.get("entry_factors") or {}
        atr = factors.get("atr14")
        try:
            atr = float(atr)
        except (TypeError, ValueError):
            return None
        return atr if atr > 0 else None

    # ---------------------------------------------------------
    # Calculate Gross PnL
    #
    # IMPORTANT:
    #
    # PnL is now based on actual BTC quantity.
    #
    # Example:
    #
    # BTC = $80,000
    # Move = $100
    # 1 lot = 0.001 BTC
    #
    # Gross PnL:
    #
    # $100 × 0.001 = $0.10
    #
    # ---------------------------------------------------------

    def _gross_pnl(
        self,
        position,
        exit_price,
    ):
        entry = float(
            position["entry"]
        )

        exit_price = float(
            exit_price
        )

        quantity = float(
            position["quantity"]
        )

        if position["side"] == "BUY":

            price_difference = (
                exit_price
                - entry
            )

        else:

            price_difference = (
                entry
                - exit_price
            )

        return (
            price_difference
            * quantity
        )

    # ---------------------------------------------------------
    # Calculate Trading Fee
    #
    # Per-symbol taker fee from the instrument spec (identical to
    # the live paper engine's economics).
    # ---------------------------------------------------------

    def _fee(
        self,
        symbol,
        price,
        quantity,
        order_type=TAKER,
        leg=None,
    ):
        """Fee for one fill.

        ``order_type`` is the SIDE that traded, not the leg it sat on:
        the entry leg can be a maker REST that was never filled, in
        which case that entry's fee is charged at the taker rate the
        take-if-crossed fallback would have paid. That decision is
        made per trade in ``_entry_fill`` and carried on the position;
        passing it here keeps one arithmetic path for every fee.

        ``leg`` is the round-trip leg (LEG_ENTRY / LEG_EXIT) so the
        Scalper Offer's free CLOSE is priced here. It defaulted to
        None before -- and with ``leg=None`` ``fee_rate`` skips its
        leg branch entirely, so the offer silently never reached the
        reported PnL: an "offer on" run still charged taker exits.
        Under the default taker/taker model with no offer, leg is
        ignored and this is byte-identical to the pre-refactor
        expression.
        """
        return (
            float(price)
            * float(quantity)
            * instrument_fee_rate(symbol, order_type, leg=leg)
        )

    def _cost_model_for(self, symbol, mode):
        """The cost model for this leg, resolved once per run."""
        if self.cost_model is not None:
            return self.cost_model
        active = getattr(self, "_active_cost_model", None)
        if active is not None:
            return active
        return cost_model_for_leg(symbol=symbol, mode=mode)

    def _policy(self):
        """The exit policy resolved for the current run."""
        policy = getattr(self, "_active_exit_policy", None)
        return policy if policy is not None else ExitPolicy.binary()

    def _entry_fill(self, symbol, entry, entry_time, mode):
        """Which side the entry filled on: maker or taker."""
        return self._cost_model_for(symbol, mode).entry_fill(
            symbol,
            entry_price=entry,
            entry_time=entry_time,
            mode=mode,
        )

    # ---------------------------------------------------------
    # Complete Trade
    # ---------------------------------------------------------

    def _complete_trade(
        self,
        position,
        candle,
        exit_data,
        balance_before,
    ):
        entry = float(
            position["entry"]
        )

        exit_price = float(
            exit_data["exit"]
        )

        quantity = float(
            position["quantity"]
        )

        lots = int(
            position["lots"]
        )

        # -----------------------------------------------------
        # Gross PnL
        # -----------------------------------------------------

        gross_pnl = self._gross_pnl(
            position,
            exit_price,
        )

        # -----------------------------------------------------
        # Fees
        # -----------------------------------------------------

        entry_fee = self._fee(
            position["symbol"],
            entry,
            quantity,
            position.get("entry_fill", TAKER),
            leg=LEG_ENTRY,
        )

        exit_fee = self._fee(
            position["symbol"],
            exit_price,
            quantity,
            position.get("exit_fill", TAKER),
            leg=LEG_EXIT,
        )

        total_fees = (
            entry_fee
            + exit_fee
        )

        # -----------------------------------------------------
        # Funding
        #
        # The third cost, and the only one whose SIGN flips by side:
        # at a positive rate longs pay and shorts RECEIVE, so a flat
        # subtraction would be wrong on the sign as well as the size.
        #
        # Unlike the journal path, a backtest IS forward-looking, so
        # funding belongs INSIDE `pnl` -- an optimistic `pnl` is what
        # the run is trying to disprove. Unpriceable (no snapshot, no
        # interval, no span, unrecognised side) stays None and is
        # subtracted as nothing, with a reason attached so the reader
        # knows the figure excludes funding rather than including a
        # measured zero.
        # -----------------------------------------------------

        opened_at = position[
            "opened_at"
        ]

        closed_at = candle[
            "time"
        ]

        from config.funding_rates import price_hold

        _funding = price_hold(
            position["symbol"],
            position["side"],
            entry * quantity,
            opened_at,
            closed_at,
        )

        funding_paid = _funding["paid"]

        if funding_paid is not None:
            funding_paid = round(funding_paid, 8)

        # -----------------------------------------------------
        # Net PnL
        # -----------------------------------------------------

        net_pnl = (
            gross_pnl
            - total_fees
        )

        if funding_paid is not None:
            net_pnl = round(
                net_pnl - funding_paid, 8
            )

        # -----------------------------------------------------
        # Risk
        # -----------------------------------------------------

        if position["side"] == "BUY":

            risk_per_unit = (
                entry
                - float(
                    position["stop_loss"]
                )
            )

        else:

            risk_per_unit = (
                float(
                    position["stop_loss"]
                )
                - entry
            )

        # -----------------------------------------------------
        # Monetary Risk
        #
        # Price risk × actual quantity
        # -----------------------------------------------------

        risk_amount = (
            risk_per_unit
            * quantity
        )

        # -----------------------------------------------------
        # R Multiple
        #
        # Fees are deliberately excluded from R calculation.
        # R represents the price-risk structure of the trade.
        # -----------------------------------------------------

        if risk_amount > 0:

            r_multiple = (
                gross_pnl
                / risk_amount
            )

        else:

            r_multiple = 0.0

        # -----------------------------------------------------
        # Balance after trade
        # -----------------------------------------------------

        balance_after = (
            float(balance_before)
            + net_pnl
        )

        return {
            "signal_id": position[
                "signal_id"
            ],

            "symbol": position[
                "symbol"
            ],

            "strategy": position[
                "strategy"
            ],

            "side": position[
                "side"
            ],

            # -------------------------------------------------
            # Price
            # -------------------------------------------------

            "entry": entry,

            "exit": exit_price,

            "stop_loss": position[
                "stop_loss"
            ],

            "take_profit": position[
                "take_profit"
            ],

            # -------------------------------------------------
            # Lot Accounting
            # -------------------------------------------------

            "lots": lots,

            "lot_size": position[
                "lot_size"
            ],

            "quantity": quantity,

            # -------------------------------------------------
            # Balance Accounting
            # -------------------------------------------------

            "balance_before": (
                float(balance_before)
            ),

            "balance_after": (
                balance_after
            ),

            # -------------------------------------------------
            # PnL
            # -------------------------------------------------

            "gross_pnl": gross_pnl,

            "entry_fee": entry_fee,

            "exit_fee": exit_fee,

            "total_fees": total_fees,

            "pnl": net_pnl,

            # -------------------------------------------------
            # Funding: reported on every record, measured or not
            # -------------------------------------------------

            "funding_paid": funding_paid,

            "funding_interval_hours": _funding[
                "interval_hours"
            ],

            "funding_reason": _funding[
                "reason"
            ],

            # -------------------------------------------------
            # Risk
            # -------------------------------------------------

            "risk_per_unit": (
                risk_per_unit
            ),

            "risk_amount": (
                risk_amount
            ),

            "r_multiple": (
                r_multiple
            ),

            # -------------------------------------------------
            # Timing
            # -------------------------------------------------

            "opened_at": opened_at,

            "closed_at": closed_at,

            "duration_seconds": (
                closed_at
                - opened_at
            ),

            # -------------------------------------------------
            # Exit
            # -------------------------------------------------

            "exit_reason": exit_data[
                "reason"
            ],

            # -------------------------------------------------
            # Decision Information
            # -------------------------------------------------

            "confidence": position[
                "confidence"
            ],

            "timeframe": position[
                "timeframe"
            ],

            "mode": position[
                "mode"
            ],

            "regime": position.get(
                "regime"
            ),

            "entry_factors": position.get(
                "entry_factors"
            ),

            "backtest": True,
        }

    # ---------------------------------------------------------
    # Extract Lots From Decision
    # ---------------------------------------------------------

    def _extract_lots(
        self,
        decision,
        balance,
        entry,
        symbol=None,
    ):
        """
        Extract the number of lots from the decision.

        Priority:

        1. decision["lots"] (already in lots)
        2. decision["position_size"] (quantity in base units -> lots)
        3. fallback = 1 lot

        decision_engine returns quantity (e.g. 0.006 BTC), not lots.
        The old code treated that quantity as lots, so int(0.006)=0
        collapsed every risk-sized trade to 1 lot. Convert via lot
        size when the value comes from position_size.
        """

        if decision.get(
            "lots"
        ) is not None:

            lots = self._normalize_lots(
                decision.get("lots")
            )

            if lots > 0:
                return lots

        qty_value = decision.get(
            "position_size"
        )

        if qty_value is not None:
            try:
                qty = float(qty_value)
            except (
                TypeError,
                ValueError,
            ):
                qty = 0

            if qty > 0:
                size = self._lot_size(symbol) if symbol else 0
                if size and size > 0:
                    import math

                    lots = max(1, int(math.floor(qty / size + 1e-9)))
                    return lots
                lots = self._normalize_lots(qty)
                if lots > 0:
                    return lots

        return 1

    # ---------------------------------------------------------
    # Run Backtest
    # ---------------------------------------------------------

    def run(
        self,
        candles,
        balance,
        symbol,
        trade_mode="SCALP",
        progress=None,
        research=None,
    ):
        candles = sorted(
            candles,
            key=itemgetter("time"),
        )

        # -------------------------------------------------
        # Precomputed indicator series (one pass over the
        # archive). The per-candle loop reads single elements
        # from these arrays instead of recomputing every
        # statistic over the sliding window — the difference
        # between O(window x archive) and O(archive) for a run.
        # -------------------------------------------------

        series = SeriesCalculator(
            candles,
            LOOKBACK_CANDLES,
        )

        # Per-run aggregation tables: one engine instance can back
        # several runs (runner reuse), so reset instead of memoizing
        # across archives.
        self._agg_tables = {}

        # -------------------------------------------------
        # Per-LEG cost model + exit policy (2026-10-02)
        #
        # Resolved ONCE here, from the explicit constructor argument
        # if given, else the environment. Both default to the
        # historical behaviour (taker/taker, binary), so a launcher
        # that passes nothing reproduces every prior export.
        #
        # The result dict carries BOTH descriptions, so a saved
        # export states which fee schedule and which exit model
        # produced it. That was the actual gap: nothing in an export
        # said whether the entry leg was priced as taker.
        # -------------------------------------------------

        resolved_cost_model = self._cost_model_for(symbol, trade_mode)
        resolved_exit_policy = ExitPolicy.from_env(
            managed_tp_trail=bool(
                os.environ.get("AEGIS_MANAGED_TP_TRAIL", "").strip().lower()
                in ("1", "true", "yes")
            ),
        )
        resolved_exit_policy = self.exit_policy or resolved_exit_policy
        # Managed TP-trail (pre-registered 2026-10-11). When the managed
        # exit model is selected AND the AEGIS_MANAGED_TP_TRAIL env is on,
        # the backtest engine tells the policy to trail the target behind
        # price the same way the live paper path does. That closes the gap
        # the pre-registration named: the classic managed A/B measured
        # trailing stop but had no trailing take-profit in the backtest
        # engine, because decision.risk.adaptive_trailing.trail_take_profit
        # was never called there. Off by default (unset env) — every
        # historical export stays identical — and the verifier in
        # tests/test_exit_policy.py asserts the export's
        # managed_tp_trail field matches the env the run actually used.
        self._active_cost_model = resolved_cost_model
        self._active_exit_policy = resolved_exit_policy

        decisions = []

        completed_trades = []

        # Per-chunk wall-clock checkpoints (stdout -> launcher log).
        # Pure diagnostics: no effect on decisions. Reveals whether
        # per-candle cost grows with run position (it does — the
        # 2026-09-20 round ran 86-110 min/launcher against a ~40 min
        # constant-cost projection; see Progress.md).
        run_started = time.perf_counter()
        run_cpu_started = time.process_time()
        last_checkpoint_time = run_started
        last_checkpoint_cpu = run_cpu_started
        last_checkpoint_index = 100
        starved_chunks = 0
        lost_seconds = 0.0

        position = None

        # -----------------------------------------------------
        # IMPORTANT
        #
        # This is the actual evolving backtest balance.
        #
        # It starts with the supplied starting balance and is
        # updated after every completed trade.
        # -----------------------------------------------------

        current_balance = float(
            balance
        )

        starting_balance = float(
            balance
        )

        # -----------------------------------------------------
        # Reset live trade manager state
        # -----------------------------------------------------

        self.analysis.decision.trade_manager.active_trade = None

        # -----------------------------------------------------
        # Minimum history
        # -----------------------------------------------------

        for index in range(
            100,
            len(candles),
        ):
            if progress is not None:
                progress.update(
                    analyzed=index - 99,
                    total=max(0, len(candles) - 100),
                    trades=len(completed_trades),
                    balance=current_balance,
                )

            if index % YIELD_EVERY == 0:
                # Yield. The engine is one CPU-bound thread that runs
                # for hours; without this it never gives the scheduler
                # an explicit slot, and on a box where something else
                # also wants a core the two spend the time preempting
                # each other. sleep(0) yields without sleeping.
                time.sleep(0)

            if index % 10000 == 0:
                now = time.perf_counter()
                cpu_now = time.process_time()
                chunk = index - last_checkpoint_index
                wall_delta = now - last_checkpoint_time
                cpu_delta = cpu_now - last_checkpoint_cpu
                # cpu/wall is the contention meter. This engine is
                # single-threaded and CPU-bound, so alone it sits at
                # ~1.0; anything materially below that is time this
                # process was runnable and simply not scheduled --
                # another engine, the app, a rebuild. The 2026-10-03
                # BTC SWING leg ran at 291.7 ms/candle while the same
                # code does 14.2 alone, and nothing in the old log
                # could tell "slow engine" from "starved engine".
                cpu_ratio = cpu_delta / wall_delta if wall_delta > 0 else 1.0
                starved = cpu_ratio < STARVED_CPU_RATIO
                if starved:
                    starved_chunks += 1
                    lost_seconds += wall_delta - cpu_delta
                # stderr on purpose: quiet_backtest() discards stdout, and
                # this is the only evidence a round carries about where
                # its wall clock went. A launcher sends both to its log.
                print(
                    f"[timing] candle {index}/{len(candles)}: "
                    f"chunk {1000.0 * wall_delta / max(chunk, 1):.1f} ms/candle, "
                    f"cpu {cpu_delta:.0f}s/{wall_delta:.0f}s "
                    f"({cpu_ratio * 100:.0f}% cpu)"
                    + ("  STARVED" if starved else "")
                    + f", cumulative {now - run_started:.0f}s, "
                    f"trades {len(completed_trades)}",
                    file=sys.stderr,
                )
                if starved:
                    print(
                        f"[contention] candle {index}: only "
                        f"{cpu_ratio * 100:.0f}% of wall time was CPU. "
                        f"{wall_delta - cpu_delta:.0f}s of this chunk went "
                        f"to something else on the machine. Another engine, "
                        f"the desktop app or a rebuild is competing; "
                        f"running two engines is ~3x slower for both.",
                        file=sys.stderr,
                    )
                last_checkpoint_time = now
                last_checkpoint_cpu = cpu_now
                last_checkpoint_index = index

            # -------------------------------------------------
            # Bounded lookback window
            #
            # Detectors and indicators see the recent window
            # only — same as live. Without this the per-candle
            # cost grows with the archive (O(n²) total), which
            # is what exhausted RAM at 86k candles.
            # -------------------------------------------------

            window_start = max(
                0,
                index + 1 - LOOKBACK_CANDLES,
            )

            visible = candles[
                window_start : index + 1
            ]

            current_candle = visible[
                -1
            ]

            # -------------------------------------------------
            # Build 5m candles
            # -------------------------------------------------

            candles_5m = self._aggregate_candles(
                candles, 5, window_start, index + 1
            )

            # -------------------------------------------------
            # Build 15m candles
            # -------------------------------------------------

            candles_15m = self._aggregate_candles(
                candles, 15, window_start, index + 1
            )

            if (
                len(candles_5m) < 60
                or len(candles_15m) < 60
            ):
                continue

            # -------------------------------------------------
            # Higher timeframe analysis
            # -------------------------------------------------

            higher_timeframes = {

                "5m": (
                    self.analysis.timeframe_summary(
                        candles_5m,
                        "5m",
                        symbol,
                        # HTF summaries analyze the AGGREGATED candles
                        # themselves — the precomputed series is 1m-
                        # indexed and the wrong scale here (caught by
                        # the A/B). The numpy kernel is the verified
                        # 1e-9-equivalent fast path over those candles.
                        indicator_data=numpy_engine.calculate(
                            candles_5m
                        ),
                    )
                ),

                "15m": (
                    self.analysis.timeframe_summary(
                        candles_15m,
                        "15m",
                        symbol,
                        indicator_data=numpy_engine.calculate(
                            candles_15m
                        ),
                    )
                ),
            }

            # -------------------------------------------------
            # First check existing position
            #
            # TP / SL must be checked BEFORE creating a new
            # decision for the current candle.
            # -------------------------------------------------

            if position is not None:

                exit_data = (
                    self._check_exit(
                        position,
                        current_candle,
                    )
                )

                if exit_data:

                    completed_trade = (
                        self._complete_trade(
                            position,
                            current_candle,
                            exit_data,
                            current_balance,
                        )
                    )

                    completed_trades.append(
                        completed_trade
                    )

                    # -----------------------------------------
                    # IMPORTANT:
                    #
                    # Balance now includes the completed
                    # trade's NET PnL after fees.
                    # -----------------------------------------

                    current_balance = (
                        completed_trade[
                            "balance_after"
                        ]
                    )

                    position = None

            # -------------------------------------------------
            # Analyze Current Market
            #
            # IMPORTANT:
            #
            # Pass the CURRENT balance, not the original
            # starting balance.
            # -------------------------------------------------

            result = self.analysis.analyze(
                visible,

                balance=current_balance,

                position=position,

                timeframe="1m",

                symbol=symbol,

                higher_timeframes=(
                    higher_timeframes
                ),

                trade_mode=trade_mode,

                backtest=True,

                # The 5m/15m aggregates built above for the HTF
                # summaries are the exact buckets scalp/swing geometry
                # needs — hand them down so the decision layer stops
                # re-bucketing the 1m window per candle (measured 2026-
                # 09-23: ~9s of a 44s 2500-candle SCALP profile).
                precomputed_5m=candles_5m,
                precomputed_15m=candles_15m,

                series=series,

                # Archive index of the current candle: the series is
                # built over the whole archive, while `visible` is a
                # sliding window — len(visible)-1 freezes at the
                # saturation index and would lock every post-warm-up
                # decision to candle LOOKBACK_CANDLES-1's indicators.
                series_index=index,
            )

            decision = result[
                "decision"
            ]

            # -------------------------------------------------
            # Store decision
            # -------------------------------------------------

            # -------------------------------------------------
            # Store decision
            #
            # Slim snapshot: no embedded analysis payload, no
            # deepcopy — the scalars consumers read survive.
            # -------------------------------------------------

            decisions.append(
                {
                    "time": current_candle[
                        "time"
                    ],

                    "price": current_candle[
                        "close"
                    ],

                    "symbol": symbol,

                    "mode": trade_mode,

                    "balance": (
                        current_balance
                    ),

                    "decision": _slim_decision(
                        decision
                    ),
                }
            )

            # -------------------------------------------------
            # Open ONLY approved signal
            # -------------------------------------------------

            if position is None:

                approved = decision.get(
                    "valid",
                    False,
                )

                side = decision.get(
                    "side"
                )

                entry = decision.get(
                    "entry"
                )

                stop_loss = decision.get(
                    "stop_loss"
                )

                take_profit = decision.get(
                    "take_profit"
                )

                # -------------------------------------------------
                # Validate basic decision
                # -------------------------------------------------

                if (
                    approved
                    and side in (
                        "BUY",
                        "SELL",
                    )
                    and entry is not None
                    and stop_loss is not None
                    and take_profit is not None
                ):

                    # NOTE (2026-10-03): an engine-level fee wall was
                    # written and then removed. `decision/risk/
                    # fee_wall.py` already enforces this rule at the
                    # decision layer (`decision_engine.py`), and does
                    # so STRICTER: FEE_TO_RISK_MAX = 0.25 refuses a
                    # trade whose fees exceed a quarter of its stop,
                    # i.e. a stop under 4x the round trip. The engine
                    # copy defaulted to 3x -- looser than what already
                    # shipped -- and measured zero rejections on the
                    # live book precisely because the decision layer
                    # had already refused them. Adding a looser second
                    # gate at the wrong layer would have been a
                    # regression and a second source of truth.
                    #
                    # The fee-share-of-MOVE problem (DOGE SCALP 297%)
                    # is untouched by either: that is fees against the
                    # price move, not against the stop.

                    entry = float(entry)

                    # ---------------------------------------------
                    # Determine lot count
                    # ---------------------------------------------

                    # ---------------------------------------------
                    # RESEARCH MODE (2026-10-03)
                    # ---------------------------------------------
                    # Record the candidate and move on. No position is
                    # opened, no entry fee is charged, and no balance is
                    # committed -- so a research run pays nothing per
                    # sample and can walk an entire archive in minutes.
                    #
                    # This exists because the live-shaped funnel yields
                    # ~18 trades per 94 days: the fee wall rejects ~99%
                    # of candidates before they can be studied. Scoring
                    # them WITHOUT opening positions turns that into
                    # thousands of labelled samples, which is the only
                    # way to find edge rather than wait for it.
                    #
                    # Placed BEFORE sizing, deliberately: a candidate is
                    # a research sample whether or not it is affordable,
                    # and an earlier attempt sat after the zero-quantity
                    # guard so a research run with balance=0 recorded
                    # nothing at all.
                    #
                    # Strictly additive. `research` is None in every
                    # normal call, so no existing path changes.
                    # ---------------------------------------------

                    if research is not None:
                        research.capture(
                            symbol=symbol,
                            trade_mode=trade_mode,
                            price=entry,
                            side=side,
                            strategy=decision.get("strategy"),
                            confidence=decision.get("confidence"),
                            structural_sl=stop_loss,
                            structural_tp=take_profit,
                            stop_fraction=(
                                abs(entry - float(stop_loss)) / entry
                                if entry
                                else 0.0
                            ),
                            tp_fraction=(
                                abs(float(take_profit) - float(stop_loss))
                                / float(stop_loss)
                                if stop_loss
                                else 0.0
                            ),
                            fee_wall_ok=True,
                            tp_floor_ok=True,
                            structural_ok=True,
                            time=current_candle["time"],
                        )
                        continue

                    lots = self._extract_lots(
                        decision,
                        current_balance,
                        entry,
                        symbol,
                    )

                    # ---------------------------------------------
                    # Determine actual BTC quantity
                    # ---------------------------------------------

                    lot_size = self._lot_size(
                        symbol
                    )

                    quantity = (
                        lots
                        * lot_size
                    )

                    # ---------------------------------------------
                    # Do not allow zero quantity
                    # ---------------------------------------------

                    if quantity <= 0:
                        continue

                    # ---------------------------------------------
                    # Entry fee
                    #
                    # This is recorded immediately as a cost
                    # associated with opening the position.
                    #
                    # We don't deduct it from current_balance
                    # yet because the position has not closed.
                    #
                    # The final completed trade deducts both
                    # entry and exit fees from realized PnL.
                    #
                    # entry_fill: under the default taker/taker model
                    # this is always "taker" — the pre-refactor
                    # behaviour. Under a "rest" leg it is maker for the
                    # entries that rested and filled, and taker for the
                    # take-if-crossed fallbacks. Decided ONCE here and
                    # carried on the position, so the fee charged at
                    # close can never disagree with the one booked at
                    # open.
                    # ---------------------------------------------

                    entry_fill = self._entry_fill(
                        symbol,
                        entry,
                        current_candle["time"],
                        trade_mode,
                    )

                    entry_fee = self._fee(
                        symbol,
                        entry,
                        quantity,
                        entry_fill,
                        leg=LEG_ENTRY,
                    )

                    # ---------------------------------------------
                    # Create position
                    # ---------------------------------------------

                    position = {

                        "signal_id": (
                            f"BT-{symbol}-"
                            f"{trade_mode}-"
                            f"{current_candle['time']}"
                        ),

                        "symbol": symbol,

                        "strategy": decision.get(
                            "strategy"
                        ),

                        "side": side,

                        "entry": entry,

                        "stop_loss": float(
                            stop_loss
                        ),

                        "take_profit": float(
                            take_profit
                        ),

                        # -----------------------------------------
                        # LOT SYSTEM
                        # -----------------------------------------

                        "lots": lots,

                        "lot_size": lot_size,

                        "quantity": quantity,

                        # -----------------------------------------
                        # Balance snapshot
                        # -----------------------------------------

                        "balance_before": (
                            current_balance
                        ),

                        # -----------------------------------------
                        # Entry fee snapshot + the fill sides that
                        # produced it. Carried on the position so the
                        # exit leg is priced by the same cost model
                        # that opened it (see _fee).
                        # -----------------------------------------

                        "entry_fee": entry_fee,

                        "entry_fill": entry_fill,

                        "exit_fill": self._cost_model_for(
                            symbol, trade_mode
                        ).exit_fill(),

                        # -----------------------------------------
                        # Timing
                        # -----------------------------------------

                        "opened_at": (
                            current_candle[
                                "time"
                            ]
                        ),

                        # -----------------------------------------
                        # Decision information
                        # -----------------------------------------

                        "confidence": decision.get(
                            "confidence",
                            0,
                        ),

                        # -----------------------------------------
                        # Market context at entry (AI learning)
                        # -----------------------------------------

                        "regime": _regime_label(
                            decision.get("market_state")
                        ),

                        "entry_factors": _entry_factors(
                            result.get("indicators"),
                            decision,
                        ),

                        "timeframe": "1m",

                        "mode": trade_mode,
                    }

        if progress is not None:
            progress.finish(
                trades=len(completed_trades),
                balance=current_balance,
            )

        # ---------------------------------------------------------
        # Final Result
        # ---------------------------------------------------------

        return {

            "symbol": symbol,

            "mode": trade_mode,

            # Candle count of THIS run. The export reads it for the
            # "candles" field (run_export.build_export), which was
            # therefore permanently null in every export written
            # before 2026-10-02 — and the hollow-export guard that
            # read it rejected all four round-7 legs. See
            # backtesting/run_export.py::_guard_candle_window.
            "total_candles": len(candles),

            # -----------------------------------------------------
            # Balance
            # -----------------------------------------------------

            "starting_balance": (
                starting_balance
            ),

            "ending_balance": (
                current_balance
            ),

            "net_pnl": (
                current_balance
                - starting_balance
            ),

            # -----------------------------------------------------
            # Decisions / Trades
            # -----------------------------------------------------

            "decisions": decisions,

            # -----------------------------------------------------
            # Speed + contention, on the RESULT
            # -----------------------------------------------------
            #
            # So "this round was slow" can be answered without a
            # profiler: cpu_seconds near wall_seconds means the engine
            # was slow, cpu_seconds far below it means the machine
            # was busy and this leg was a passenger. The two have very
            # different fixes and used to look identical in the log.

            "wall_seconds": time.perf_counter() - run_started,

            "cpu_seconds": time.process_time() - run_cpu_started,

            "starved_chunks": starved_chunks,

            "starved_seconds": lost_seconds,

            "completed_trades": (
                completed_trades
            ),

            "open_position": position,

            # -----------------------------------------------------
            # Fee Information
            # -----------------------------------------------------

            "fee_rate": self.fee_rate,

            # -----------------------------------------------------
            # Cost model + exit policy (2026-10-02)
            #
            # Recorded on the RESULT so run_export can persist the
            # assumption into the export and the experiment registry.
            # An export that does not say how its entry leg was priced
            # cannot be compared against one that used a different
            # schedule.
            # -----------------------------------------------------

            "cost_model": self._cost_model_for(
                symbol, trade_mode
            ).describe(symbol),

            "exit_policy": self._policy().describe(),

            # -----------------------------------------------------
            # Lot Information
            # -----------------------------------------------------

            "lot_size": self._lot_size(
                symbol
            ),
        }