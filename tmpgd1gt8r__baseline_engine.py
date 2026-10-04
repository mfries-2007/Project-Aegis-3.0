"""
AEGIS Historical Backtesting Engine
"""

from copy import deepcopy

import numpy as np
import sys
import time

from config.instruments import (
    TAKER_FEE_WITH_GST,
    fee_rate as instrument_fee_rate,
    lot_size as instrument_lot_size,
)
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
# candle work constant instead of growing with the archive â€” the
# change that lets 86k-candle runs fit in 8GB of RAM.
# ---------------------------------------------------------------

LOOKBACK_CANDLES = 1500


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
    """Per-trade market factors at entry â€” the compact feature row that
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
    # Lot sizes and fees come from config/instruments.py â€” the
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
    ):
        self.analysis = analysis_service

        if fee_rate is None:
            fee_rate = self.DEFAULT_FEE_RATE

        self.fee_rate = float(fee_rate)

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
        whole sorted archive â€” built once per run, read per candle."""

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
        [start, end) â€” the engine's visible window.

        Replaces the (start_index, minutes) memo, which was wrong on
        both sides: during warm-up the key is constant while the window
        grows (stale aggregations for ~1400 candles â€” caught by the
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
        if position is None:
            return None

        side = position["side"]

        sl = position["stop_loss"]
        tp = position["take_profit"]

        high = candle["high"]
        low = candle["low"]

        # -----------------------------------------------------
        # BUY
        # -----------------------------------------------------

        if side == "BUY":

            sl_hit = low <= sl
            tp_hit = high >= tp

        # -----------------------------------------------------
        # SELL
        # -----------------------------------------------------

        else:

            sl_hit = high >= sl
            tp_hit = low <= tp

        # -----------------------------------------------------
        # Both levels touched in same candle.
        #
        # OHLC data cannot tell us which occurred first.
        #
        # Conservative assumption:
        # STOP LOSS first.
        # -----------------------------------------------------

        if sl_hit:

            return {
                "exit": sl,
                "reason": "STOP LOSS",
            }

        if tp_hit:

            return {
                "exit": tp,
                "reason": "TAKE PROFIT",
            }

        return None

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
    # $100 Ã— 0.001 = $0.10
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
    ):
        return (
            float(price)
            * float(quantity)
            * instrument_fee_rate(symbol, "taker")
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
        )

        exit_fee = self._fee(
            position["symbol"],
            exit_price,
            quantity,
        )

        total_fees = (
            entry_fee
            + exit_fee
        )

        # -----------------------------------------------------
        # Net PnL
        # -----------------------------------------------------

        net_pnl = (
            gross_pnl
            - total_fees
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
        # Price risk Ã— actual quantity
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

        opened_at = position[
            "opened_at"
        ]

        closed_at = candle[
            "time"
        ]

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
    ):
        candles = sorted(
            candles,
            key=itemgetter("time"),
        )

        # -------------------------------------------------
        # Precomputed indicator series (one pass over the
        # archive). The per-candle loop reads single elements
        # from these arrays instead of recomputing every
        # statistic over the sliding window â€” the difference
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

        decisions = []

        completed_trades = []

        # Per-chunk wall-clock checkpoints (stdout -> launcher log).
        # Pure diagnostics: no effect on decisions. Reveals whether
        # per-candle cost grows with run position (it does â€” the
        # 2026-09-20 round ran 86-110 min/launcher against a ~40 min
        # constant-cost projection; see Progress.md).
        run_started = time.perf_counter()
        last_checkpoint_time = run_started
        last_checkpoint_index = 100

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

            if index % 10000 == 0:
                now = time.perf_counter()
                chunk = index - last_checkpoint_index
                # stderr on purpose: quiet_backtest() discards stdout, and
                # this is the only evidence a round carries about where
                # its wall clock went. A launcher sends both to its log.
                print(
                    f"[timing] candle {index}/{len(candles)}: "
                    f"chunk {1000.0 * (now - last_checkpoint_time) / max(chunk, 1):.1f} ms/candle, "
                    f"cumulative {now - run_started:.0f}s, "
                    f"trades {len(completed_trades)}",
                    file=sys.stderr,
                )
                last_checkpoint_time = now
                last_checkpoint_index = index

            # -------------------------------------------------
            # Bounded lookback window
            #
            # Detectors and indicators see the recent window
            # only â€” same as live. Without this the per-candle
            # cost grows with the archive (O(nÂ²) total), which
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
                        # themselves â€” the precomputed series is 1m-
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
                # needs â€” hand them down so the decision layer stops
                # re-bucketing the 1m window per candle (measured 2026-
                # 09-23: ~9s of a 44s 2500-candle SCALP profile).
                precomputed_5m=candles_5m,
                precomputed_15m=candles_15m,

                series=series,

                # Archive index of the current candle: the series is
                # built over the whole archive, while `visible` is a
                # sliding window â€” len(visible)-1 freezes at the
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
            # deepcopy â€” the scalars consumers read survive.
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

                    entry = float(
                        entry
                    )

                    # ---------------------------------------------
                    # Determine lot count
                    # ---------------------------------------------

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
                    # ---------------------------------------------

                    entry_fee = self._fee(
                        symbol,
                        entry,
                        quantity,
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
                        # Entry fee snapshot
                        # -----------------------------------------

                        "entry_fee": entry_fee,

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

            "completed_trades": (
                completed_trades
            ),

            "open_position": position,

            # -----------------------------------------------------
            # Fee Information
            # -----------------------------------------------------

            "fee_rate": self.fee_rate,

            # -----------------------------------------------------
            # Lot Information
            # -----------------------------------------------------

            "lot_size": self._lot_size(
                symbol
            ),
        }