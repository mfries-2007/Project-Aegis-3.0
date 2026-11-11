"""
AEGIS Historical Backtesting Engine
"""

from collections import deque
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
    tick_size as instrument_tick_size,
)
from backtesting.cost_model import MAKER, TAKER, CostModel, cost_model_for_leg
from decision.decision_engine import FUNNEL
from decision.exit_policy import ExitPolicy


# ------------------------------------------------------------------
# Multi-slot execution + daily loss cap (2026-10-23, ETH swing
# procedure, operator-approved D9)
#
# The single-slot engine (and live trade_manager) held one position at
# a time; the D7 counters measured 1524 approved-signal bars dropped
# while in position -- roughly 6x the executed set -- which is the
# ONLY measured source of the frequency shortfall (0.73/day against
# the pre-registered 1.0-3.0/day bar; every admission-side lever was
# tested and could not reach through it, D8). The engine now holds up
# to MAX_OPEN_POSITIONS concurrent positions, each sized independently
# off the realised balance, and refuses new opens for the rest of the
# candle-day once the running balance is below
# daily_start_balance x (1 - DAILY_LOSS_CAP).
#
# The decision layer still sees exactly ONE position (the primary
# slot, position = positions[0]), so its context contract -- and the
# behaviour of every existing decision path -- is unchanged. Later
# slots are engine-managed mirrors of the same approved signal; their
# exits are enforced by _check_exit (SL/TP) like the primary's.
#
# Env overrides for the operator; the defaults are the D9
# pre-registered values. An INVALID value falls back to the default
# (same policy as trade_manager._cooldown_seconds) -- these are
# session-discipline knobs, not fill claims.
# ------------------------------------------------------------------


def _env_int(name, default):
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_float(name, default):
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


MAX_OPEN_POSITIONS = max(1, _env_int("AEGIS_MAX_OPEN_POSITIONS", 2))
DAILY_LOSS_CAP = _env_float("AEGIS_DAILY_LOSS_CAP", 0.05)

# D11 confidence admission gate (2026-10-23). Opens whose decision
# confidence is below this are refused and counted
# (FUNNEL["open_refused_low_confidence"]). D10's decomposition showed
# conf-70 approvals are negative-expectancy after costs in BOTH slots
# (slot1 -0.298R n=11, slot2 -0.465R n=7) while conf-80 is positive
# (+0.232R / +0.130R). Default 0.0 = gate disabled = legacy behaviour,
# so every other launcher (BTC/DOGE/XRP) is untouched; the ETH dev
# loop sets 80 via env (see tools/eth_dev_harness.py).
MIN_ENTRY_CONFIDENCE = _env_float("AEGIS_MIN_ENTRY_CONFIDENCE", 0.0)


def min_entry_confidence(symbol=None, mode=None):
    """Entry-confidence floor, scoped to the cell it is calibrated on.

    A single global AEGIS_MIN_ENTRY_CONFIDENCE cannot be honest: the
    floor was fitted on ETH swing (D11), where the ladder was measured
    at 80. The confidence score is built from a different strategy mix
    per symbol/mode, so its practical distribution differs -- measured
    2026-11-02 on XRPUSD SWING: 73 valid decisions, every one refused
    against the global 80, while the whole distribution sat at 41-79.
    A floor above the distribution's practical ceiling is a permanent
    no-trade switch, not a quality filter.

    Resolution order: AEGIS_MIN_ENTRY_CONFIDENCE_<SYMBOL>_<MODE>,
    then AEGIS_MIN_ENTRY_CONFIDENCE_<SYMBOL>, then the global.
    Unset everywhere keeps today's behaviour byte-identical.
    """
    symbol = (symbol or "").strip().upper()
    mode = (mode or "").strip().upper()
    for key in (f"{symbol}_{mode}", symbol, mode):
        if not key.strip("_"):
            continue
        raw = os.environ.get(
            f"AEGIS_MIN_ENTRY_CONFIDENCE_{key}", ""
        ).strip()
        if raw:
            try:
                return float(raw)
            except ValueError:
                continue
    return MIN_ENTRY_CONFIDENCE

# D14 passive-order exit leg (2026-10-24). A TAKE PROFIT is a
# resting limit -- the live bracket's nested take_profit leg is a
# limit order (execution/order_manager.py, POST /v2/orders/bracket)
# -- so it fills as MAKER; a STOP LOSS crosses the book and stays
# taker regardless of this setting. "taker" (default) = the legacy
# stamped-exit_fill behaviour for every run that has not exported
# it. PARTIAL TARGET exits also stay taker: only the plain target
# limit is credited, deliberately.
TP_EXIT_LEG = os.environ.get("AEGIS_TP_EXIT_LEG", "taker").strip().lower()

# D6 stop leg (2026-10-25, DOGE swing procedure D6). A STOP LOSS
# whose order rests AT the stop price (stop-limit) earns the maker
# rate when the fill comes from a touch -- which is the fill model
# the engine already uses for stops, and the same registered
# rest-candidate assumption the entries run at (p=1.0). "maker"
# only REPRICES that fill; it does not change when a stop fills.
# The touch/gap mix is registered as the p-band in the procedure
# doc and gets measured in the paper trade before go-live.
# "taker" (default) = legacy behaviour for every run that has not
# exported it, exactly like TP_EXIT_LEG.
SL_EXIT_LEG = os.environ.get("AEGIS_SL_EXIT_LEG", "taker").strip().lower()
from indicators import numpy_engine
from indicators.series_engine import SeriesCalculator

# Higher-timeframe context multipliers, in BASE CANDLES.
#
# The backtest has always labelled its analysis "1m" and built the two
# context frames as 5x and 15x the candle it was given, which on 1m base
# bars is 5m and 15m -- the historical behaviour, preserved at 5/15.
#
# At a coarser base (2026-11-04, XRP SWING on 15m) those defaults mean
# 75m and 225m, NOT the 1h/4h the live scanner will supply above a 15m
# analysis. A backtest whose context shape differs from live's is not a
# measurement of live, so the multipliers are a knob: set them to the
# live ratio (15m base -> 4 and 16) before claiming parity.
HTF_MULT_A = max(1, int(os.environ.get("AEGIS_HTF_MULT_A") or 5))
HTF_MULT_B = max(1, int(os.environ.get("AEGIS_HTF_MULT_B") or 15))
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
        stress=None,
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

        # Stress knobs (§4.2 lines 8-9, added 2026-10-20). All three
        # default to IDENTITY: stress=None is behaviourally identical
        # to the pre-knob engine (the multiplier is a multiply by 1.0,
        # the tick count and the delay are both 0, and the delay loop
        # below pops the decision it just pushed).
        #
        #   fee_multiplier   every fee this engine charges is scaled.
        #                    PRICING ONLY: the decision layer's fee
        #                    wall (decision/risk/fee_wall.py) still
        #                    prices at nominal rates, so the stress
        #                    never re-admits a refused trade — it only
        #                    costs more per fill, the conservative
        #                    direction for §4.2 line 8.
        #   slippage_ticks   fills move AGAINST us per side: entry
        #                    +tick (BUY) / -tick (SELL) applied at OPEN
        #                    so sizing, fees, R and trailing all see
        #                    the true fill; exit mirrored in
        #                    _complete_trade. Stop/target HIT tests use
        #                    the raw candle range — slippage prices
        #                    the FILL, it does not move the levels.
        #   signal_delay     decisions apply N candles late. The
        #                    delayed fill transacts at the LATE
        #                    candle's close (you are late: you pay
        #                    today's price), while the signal's
        #                    absolute stop/target levels are kept.
        #                    A candle with no ready decision trades
        #                    on a neutral {"valid": False} dict.
        #                    Exits are resting orders (stops/targets),
        #                    NOT signals, and are deliberately not
        #                    delayed.
        (
            self.stress_fee_multiplier,
            self.stress_slippage_ticks,
            self.stress_signal_delay,
        ) = self._normalize_stress(stress)

        # Delayed-decision queue for signal_delay: holds at most
        # delay+1 decisions, oldest first.
        self._signal_queue = deque()

        # Per-run 5m/15m aggregation tables (see _aggregate_candles);
        # rebuilt at the start of every run().
        self._agg_tables = {}

    @staticmethod
    def _normalize_stress(stress):
        """Validate a stress block; return (fee_multiplier, ticks, delay).

        Unknown keys raise: a typo'd knob that silently defaults to
        identity would read as "the cell survived the stress" when the
        stress never ran.
        """
        if stress is None:
            return 1.0, 0, 0
        if not isinstance(stress, dict):
            raise ValueError(
                "stress must be a dict or None, got "
                f"{type(stress).__name__}"
            )
        unknown = set(stress) - {
            "fee_multiplier", "slippage_ticks", "signal_delay"
        }
        if unknown:
            raise ValueError(
                f"stress has unknown key(s): {sorted(unknown)}"
            )
        multiplier = float(stress.get("fee_multiplier", 1.0))
        if multiplier < 0.0:
            raise ValueError(
                f"stress fee_multiplier={multiplier} must be >= 0"
            )
        ticks = int(stress.get("slippage_ticks", 0))
        if ticks < 0:
            raise ValueError(
                f"stress slippage_ticks={ticks} must be >= 0"
            )
        delay = int(stress.get("signal_delay", 0))
        if delay < 0:
            raise ValueError(
                f"stress signal_delay={delay} must be >= 0"
            )
        return multiplier, ticks, delay

    def stress_describe(self):
        """The stress block for the result/sidecar: identity when off."""
        return {
            "fee_multiplier": self.stress_fee_multiplier,
            "slippage_ticks": self.stress_slippage_ticks,
            "signal_delay": self.stress_signal_delay,
            "active": (
                self.stress_fee_multiplier != 1.0
                or self.stress_slippage_ticks > 0
                or self.stress_signal_delay > 0
            ),
        }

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
            symbol=position.get("symbol"),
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
        fee = (
            float(price)
            * float(quantity)
            * instrument_fee_rate(symbol, order_type, leg=leg)
        )
        # §4.2 line 8 stress: x1.5 fees. A multiply by the identity
        # 1.0 is exact in IEEE-754, so an unstressed run is unchanged.
        if self.stress_fee_multiplier != 1.0:
            fee = fee * self.stress_fee_multiplier
        return fee

    def _stress_entry_price(self, symbol, side, entry):
        """Entry fill moved one tick per side AGAINST us (0 = identity)."""
        if not self.stress_slippage_ticks:
            return entry
        tick = instrument_tick_size(symbol) or 0.0
        if not tick:
            return entry
        shift = tick * self.stress_slippage_ticks
        return entry + shift if side == "BUY" else entry - shift

    def _stress_exit_price(self, symbol, side, exit_price):
        """Exit fill moved one tick per side AGAINST us (0 = identity)."""
        if not self.stress_slippage_ticks:
            return exit_price
        tick = instrument_tick_size(symbol) or 0.0
        if not tick:
            return exit_price
        shift = tick * self.stress_slippage_ticks
        return exit_price - shift if side == "BUY" else exit_price + shift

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

        # Stress slippage on the EXIT fill: one tick per side
        # AGAINST the trader. Stops/targets are resting orders, so a
        # fill at the level is optimistic by exactly this much. Hit
        # tests above ran on the raw candle range; this prices the
        # fill only.
        exit_price = self._stress_exit_price(
            position["symbol"],
            position["side"],
            exit_price,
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

        # D14: when AEGIS_TP_EXIT_LEG=maker, a TAKE PROFIT exit is
        # priced as the resting limit it is. D6 (2026-10-25): when
        # AEGIS_SL_EXIT_LEG=maker, a STOP LOSS exit the engine
        # already filled BY TOUCH at the stop price is priced as the
        # resting limit a stop-limit places there (registered p-band
        # in the procedure doc; repricing only, the fill decision is
        # untouched). Both default taker = legacy stamped exit_fill.
        exit_fill = position.get("exit_fill", TAKER)
        if (
            TP_EXIT_LEG == "maker"
            and "TAKE PROFIT" in str(
                exit_data.get("reason", "")
            ).upper()
        ):
            exit_fill = MAKER
        elif (
            SL_EXIT_LEG == "maker"
            and "STOP LOSS" in str(
                exit_data.get("reason", "")
            ).upper()
        ):
            exit_fill = MAKER
        exit_fee = self._fee(
            position["symbol"],
            exit_price,
            quantity,
            exit_fill,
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
        3. fallback = 1 lot ONLY when the decision carries no size at all

        A decision that DOES carry position_size <= 0 is a refusal by the
        sizing engine and returns 0 lots: at a $5 balance most fine-lot
        symbols cannot size a fee-clearing stop, and the old fallback turned
        every one of those refusals into a full lot.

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

                    lots = int(math.floor(qty / size + 1e-9))
                    if lots > 0:
                        return lots
                    # Fits less than one lot: the position is not
                    # executable. Falling through to the 1-lot fallback
                    # (the old behaviour) opened a full lot on a size the
                    # risk engine had just refused -- measured 2026-11-11:
                    # $5/100x BTC sizes to 0.000716 of a 0.001 lot, the
                    # engine answered 0.0, and the backtest still traded
                    # 1 lot, so 10x and 100x produced byte-identical books.
                    return 0
                lots = self._normalize_lots(qty)
                if lots > 0:
                    return lots
                return 0

            # An explicit non-positive position_size is the sizing engine's
            # refusal (unaffordable at this balance/stop/lot), not missing
            # information: honour it instead of opening a default lot.
            return 0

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

        # Fresh decision queue per run: a second run on the same
        # engine must not pop the previous run's first decision
        # (signal_delay > 0 would otherwise leak across runs).
        self._signal_queue.clear()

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

        positions = []
        position = None

        # Daily loss cap state (candle-day keyed, UTC).
        _day_key = None
        daily_start_balance = None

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
                candles, HTF_MULT_A, window_start, index + 1
            )

            # -------------------------------------------------
            # Build 15m candles
            # -------------------------------------------------

            candles_15m = self._aggregate_candles(
                candles, HTF_MULT_B, window_start, index + 1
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

            if positions:

                _still_open = []

                for _p in positions:

                    exit_data = (
                        self._check_exit(
                            _p,
                            current_candle,
                        )
                    )

                    if not exit_data:
                        _still_open.append(_p)
                        continue

                    completed_trade = (
                        self._complete_trade(
                            _p,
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

                positions = _still_open

            # Primary slot: the decision layer still sees ONE
            # position (its context contract is unchanged). Later
            # slots are engine-managed mirrors (SL/TP via _check_exit)
            # and never gate the decision itself.
            position = positions[0] if positions else None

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
            # Stress signal delay (§4.2 line 9)
            #
            # The decision is applied `stress_signal_delay` candles
            # late. At the default 0 this is the identity: the
            # decision is pushed and immediately popped back. A
            # candle with no ready decision (the first `delay`
            # candles, or a fresh queue after restart) trades on a
            # neutral dict, so the open gate below reads .get()s
            # that are all False/None and opens nothing.
            #
            # Recorded AFTER this substitution in `decisions`, so the
            # per-candle log shows what was APPLIED, which is the
            # thing the equity curve is made of.
            # -------------------------------------------------

            self._signal_queue.append(decision)
            if len(self._signal_queue) > self.stress_signal_delay:
                decision = self._signal_queue.popleft()
            else:
                decision = {"valid": False}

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
            #
            # DIAGNOSTIC (2026-10-23, ETH swing procedure D7): an
            # approved decision arriving while the single position
            # slot is occupied is dropped silently -- invisible to
            # every existing counter. Count it so the supply ceiling
            # of single-slot execution is measured, not assumed.
            # Behaviour-neutral: increments only.
            if (
                decision.get("valid", False)
                and len(positions) >= MAX_OPEN_POSITIONS
            ):
                FUNNEL["approved_blocked_in_position"] += 1

            # Daily loss cap (candle-day, UTC): once the running
            # balance has fallen below the day's start by
            # DAILY_LOSS_CAP, no new opens until the next candle-day.
            _day = int(current_candle["time"]) // 86400
            if _day != _day_key:
                _day_key = _day
                daily_start_balance = current_balance
            _daily_cap_ok = (
                current_balance
                >= daily_start_balance * (1.0 - DAILY_LOSS_CAP)
            )

            if (
                len(positions) < MAX_OPEN_POSITIONS
                and not _daily_cap_ok
            ):
                # Cap refusal (session discipline, observable in the
                # funnel): a slot is free but today's loss budget is
                # spent. Counted on approved bars only, so the number
                # reads as blocked SUPPLY, not blocked noise.
                if decision.get("valid", False):
                    FUNNEL["open_refused_daily_cap"] += 1

            if (
                len(positions) < MAX_OPEN_POSITIONS
                and _daily_cap_ok
            ):

                approved = decision.get(
                    "valid",
                    False,
                )

                # D11 confidence gate: a valid decision below the
                # floor is refused AND counted, so the funnel keeps
                # measuring blocked supply (same idiom as the daily
                # cap refusal). Runs before sizing so nothing is
                # computed for a trade that will not open.
                _entry_floor = min_entry_confidence(
                    decision.get("symbol") or symbol, trade_mode
                )

                if (
                    approved
                    and _entry_floor > 0
                    and float(
                        decision.get("confidence") or 0
                    )
                    < _entry_floor
                ):
                    FUNNEL["open_refused_low_confidence"] += 1
                    continue

                side = decision.get(
                    "side"
                )

                entry = decision.get(
                    "entry"
                )

                # Stress signal delay (§4.2 line 9): a late fill
                # transacts at THIS candle's close, not at the
                # signal's stale level — the whole cost of being one
                # candle late is the price that moved in between.
                # Stop/target stay as the signal drew them. At the
                # default delay of 0 this branch never runs.
                if self.stress_signal_delay and entry is not None:
                    entry = float(
                        current_candle["close"]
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

                    # Stress slippage on the ENTRY fill: one tick
                    # per side AGAINST the trader. Applied before
                    # sizing so lots, fees, R and every downstream
                    # figure see the true fill. The signal's absolute
                    # stop/target levels are kept — slippage prices
                    # the fill, it does not redraw the levels.
                    #
                    # Placed AFTER the research branch: a research
                    # candidate never opens a position, so there is
                    # no fill to slide.
                    entry = self._stress_entry_price(
                        symbol,
                        side,
                        entry,
                    )

                    lots = self._extract_lots(
                        decision,
                        current_balance,
                        entry,
                        symbol,
                    )

                    # ---------------------------------------------
                    # D10 per-slot risk split (2026-10-23)
                    #
                    # D9 sized BOTH slots at the decision's full
                    # quantity, so enabling slot 2 silently DOUBLED
                    # per-signal risk: median $1.14 per slot x 2 =
                    # ~4.6% of balance per signal. That confound, not
                    # the second slot itself, is what degraded D9
                    # (PF 1.08 vs 1.25, fee share 62% vs 23.7%, DD
                    # 109.5%). Each slot now carries
                    # decision_lots / MAX_OPEN_POSITIONS, so TOTAL
                    # per-signal risk equals exactly the single-slot
                    # risk the decision approved. Lot floor is 1
                    # (cannot trade fractional lots); D9's cell has
                    # min lots=2 so every trade in it splits cleanly.
                    # At MAX_OPEN_POSITIONS=1 this is the legacy
                    # quantity, unchanged.
                    # ---------------------------------------------

                    if MAX_OPEN_POSITIONS > 1:
                        lots = max(
                            1,
                            int(
                                float(lots) / MAX_OPEN_POSITIONS
                                + 1e-9
                            ),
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
                        FUNNEL["open_refused_zero_quantity"] += 1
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

                    # Second and later slots ride the same approved
                    # signal; position stays the PRIMARY slot so the
                    # decision layer's context never changes.
                    positions.append(position)
                    position = positions[0]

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
            # Stress knobs (§4.2 lines 8-9)
            #
            # Recorded on the RESULT so a stress sidecar can state
            # exactly which knobs produced its numbers; identity
            # (active: false) on every normal run.
            # -----------------------------------------------------

            "stress": self.stress_describe(),

            # -----------------------------------------------------
            # Lot Information
            # -----------------------------------------------------

            "lot_size": self._lot_size(
                symbol
            ),
        }