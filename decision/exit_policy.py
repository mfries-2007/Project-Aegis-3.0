"""Shared exit policy — one owner for BINARY vs MANAGED exits.

The extraction this module performs, and why it was worth doing before
touching anything else:

**The backtest and the live path disagreed, silently.** The backtest
engine's ``_check_exit`` is BINARY: a position exits at its stop or
its target, full size, and nothing else ever happens while it is
open. The decision engine, on every candle, computes a trailing stop,
a break-even stop and a three-target partial-exit ladder, and
``paper_trading/automation.py`` applies all three to live paper
positions. So every published backtest number described a position
management style that the system does not use, and nobody could tell
from the export which one produced it.

That is a measurement bug before it is a modelling bug: you cannot
A/B a trailing stop when the backtest has no trailing stop.

**Two modes, one code path.**

    AEGIS_EXIT_MODEL=binary   (DEFAULT) SL/TP only, full size. Exactly
                               what every historical export measured.
    AEGIS_EXIT_MODEL=managed  trailing + break-even + partial ladder,
                               evaluated candle-by-candle.
    AEGIS_MANAGED_TP_TRAIL=1       (opt-in, managed only) trailing
                               take-profit: the target tracks price
                               once the trade has earned +1.5R of its
                               initial risk, the same rule the demo and
                               paper management layers use
                               (decision/risk/adaptive_trailing).

``binary`` is the default and must stay that way. Nine rounds of
evidence in data/backtests/ and docs/ROUND_CHANGES.md were collected
under binary exits; flipping the default silently would make every
comparison against them invalid, and the guard below exists precisely
because that failure mode is silent.

**What MANAGED does NOT do.** It is not a claim that managed exits are
better. Trail/break-even/partial each have a well-known failure mode
(they cut winners early, they lock a loss into a "free" trade after a
fee, they shrink the position exactly when the edge is working), and
the honest way to find out which one dominates is to run the same
leg both ways and compare — which is only possible once both paths
live in one place. The default stays binary until a leg's evidence
says otherwise, per the pre-registered gate in docs/ROUND_CHANGES.md.

The policy is a pure function of (position state, candle, policy
config). No I/O, no clock, no engine state — so the backtest engine
and the decision engine can call the SAME object and cannot drift.
"""

from __future__ import annotations

import os

from decision.risk.fee_wall import (
    fee_covered_stop_price,
    round_trip_composition,
)

# Exit models.
BINARY = "binary"
MANAGED = "managed"

VALID_MODELS = (BINARY, MANAGED)
DEFAULT_MODEL = BINARY

MODEL_ENV = "AEGIS_EXIT_MODEL"
MANAGED_TP_TRAIL_ENV = "AEGIS_MANAGED_TP_TRAIL"

# Managed-parameter env knobs (2026-10-09). The MODEL is chosen by
# AEGIS_EXIT_MODEL; these address the three managed parameters so a
# measured parameter set can be run without forking code:
#
#     AEGIS_TRAIL_ATR_MULT      trailing distance, in ATRs
#     AEGIS_TRAIL_R_MULT        trailing distance, in R (geometry-
#                               anchored; WINS over the ATR anchor
#                               when the caller passes initial_risk)
#     AEGIS_BREAKEVEN_AT_R      break-even activation, in R
#     AEGIS_PARTIAL_FRACTIONS   ladder fractions, "1.0" or "0.3,0.3,0.4"
#
# WHY AN R ANCHOR AND AN ATR ANCHOR BOTH EXIST (2026-10-10)
# ---------------------------------------------------------
# The trail used to be anchored ONLY to whatever `atr` the caller
# passed, and the backtest engine passes entry_factors["atr14"] — the
# 1m ATR the strategy happened to see at entry. The scalp STOP is
# 2.2 x 5m ATR (docs/SCALP_FEE_REDESIGN.md), so on XRP the trail
# (~1.2 x 1m ATR) sat at barely half the stop the trade was opened
# with: the trail cut winners at 22.7% WR and the tuned 30d A/B lost
# money (docs/XRP_EXIT_VERDICT_2026_10_10.md). Anchoring the trail to
# the position's OWN initial risk — the same geometry the stop was
# built from, on any timeframe — makes the trail and the stop agree
# by construction instead of by luck.
#
# THE FEE-WALL FLOOR (2026-10-10)
# -------------------------------
# A trailed stop that tightens closer to price than the fee wall
# (decision/risk/fee_wall.min_stop_fraction: ~0.472% of price at
# taker-taker) leaves a remaining risk distance smaller than the
# round-trip fee: every subsequent stop-out pays more to exit than
# the distance it protected. The trail therefore never tightens
# inside the wall — the floor can only WIDEN the trail distance,
# never shorten it, so it cannot turn a hold into a premature exit.
#
# WHY: the first XRP A/B (30d, 1m, 2026-10-09) measured the managed
# DEFAULTS on a 5m-ATR-anchored scalp stop and they were destructive —
# 1.2 ATR of trail is barely half the 2.2-ATR stop, so the trail cut
# winners at 22.7% WR and the 30/60/100% ladder doubled the trade count
# (119 vs 66 binary) and the fees. Net went 66 trades / +6.41 / PF 1.05
# to 119 trades / -41.45 / PF 0.28. That is a PARAMETER result, not a
# verdict on trailing, and the only way to test a different set without
# editing this file is to let the run state it. Unset means the
# documented default, so an unconfigured run is bit-identical.
TRAIL_MULT_ENV = "AEGIS_TRAIL_ATR_MULT"
TRAIL_R_MULT_ENV = "AEGIS_TRAIL_R_MULT"
BREAKEVEN_ENV = "AEGIS_BREAKEVEN_AT_R"
PARTIALS_ENV = "AEGIS_PARTIAL_FRACTIONS"


def _env_float(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ExitPolicyError(f"{name}={raw!r} must be a number") from exc
    if value <= 0:
        raise ExitPolicyError(f"{name}={raw!r} must be positive")
    return value


def _env_optional_float(name, default):
    """Like _env_float, but unset/empty means the default (which may
    itself be None for the optional anchors)."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return _env_float(name, default)


def _env_fractions(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        values = tuple(
            float(part) for part in raw.split(",") if part.strip()
        )
    except ValueError as exc:
        raise ExitPolicyError(
            f"{name}={raw!r} must be comma-separated numbers"
        ) from exc
    if not values:
        raise ExitPolicyError(
            f"{name}={raw!r} must name at least one fraction"
        )
    return values


class ExitPolicyError(ValueError):
    """An exit policy that cannot be evaluated."""


def _env_model(default=DEFAULT_MODEL):
    raw = os.environ.get(MODEL_ENV, "").strip().lower()
    if not raw:
        return default
    if raw not in VALID_MODELS:
        raise ExitPolicyError(
            f"{MODEL_ENV}={raw!r} must be one of {VALID_MODELS}"
        )
    return raw


def current_model(default=DEFAULT_MODEL):
    """The active exit model, from the environment."""
    return _env_model(default)


def normalize_model(model=None, default=DEFAULT_MODEL):
    """Validate an explicit model, falling back to the environment."""
    if model is None:
        return current_model(default)
    if model not in VALID_MODELS:
        raise ExitPolicyError(
            f"model={model!r} must be one of {VALID_MODELS}"
        )
    return model


def normalize_boolean_or(instance, value):
    """Coerce a managed-tp-trail flag for ExitPolicy.__init__.

    Accepts None/False/True/'0'/'1'/'off'/'on'/'false'/'true' and any
    string or bytes that looks like one of those after strip/lower. The
    first positional arg is the instance whose managed_tp_trail attribute
    this helper is wiring, so callers can keep the ``self`` form without
    importing a separate coerce helper.
    """
    if value is None or value is False:
        return False
    if value is True:
        return True
    raw = str(value).strip().lower()
    if raw in ("", "0", "off", "false", "no"):
        return False
    if raw in ("1", "on", "true", "yes"):
        return True
    raise ExitPolicyError(
        f"managed_tp_trail={value!r} is not a recognised boolean-ish value"
    )
    value = str(model).strip().lower()
    if value not in VALID_MODELS:
        raise ExitPolicyError(
            f"exit model {model!r} must be one of {VALID_MODELS}"
        )
    return value


# Managed-exit defaults. Deliberately conservative, and every value
# here is a PLACEHOLDER to be tuned per cell with evidence — not a
# claim. See the module docstring on why managed is not the default.
DEFAULT_TRAIL_ATR_MULT = 1.2        # matches TrailingStop's 1.2
# None = the ATR anchor above stays authoritative (bit-identical to
# every historical MANAGED run). Set via AEGIS_TRAIL_R_MULT to anchor
# the trail to the position's initial risk instead.
DEFAULT_TRAIL_R_MULT = None
DEFAULT_BREAKEVEN_AT_R = 1.0       # move stop to entry at +1R

# Fee-wall floor, resolved once. Lazy: min_stop_fraction pulls
# config.instruments, and this module is imported by the backtest
# engine's hot loop — resolve on first use, cache the float.
_FEE_FLOOR_FRACTION = None


def _fee_floor_fraction():
    """Stop distance (fraction of price) below which the fee eats the
    risk: the same wall entries are clamped to, applied to the trail.

    Fail-soft: if the wall cannot be resolved the trail behaves exactly
    as it did before the floor existed — a missing constant must never
    be the thing that kills a managed run.
    """
    global _FEE_FLOOR_FRACTION
    if _FEE_FLOOR_FRACTION is None:
        try:
            from decision.risk.fee_wall import min_stop_fraction

            _FEE_FLOOR_FRACTION = float(min_stop_fraction())
        except Exception:  # noqa: BLE001
            _FEE_FLOOR_FRACTION = 0.0
    return _FEE_FLOOR_FRACTION
DEFAULT_PARTIAL_FRACTIONS = (0.30, 0.30, 0.40)

# Where each partial leg sits along the entry->target distance. These
# mirror decision/execution/partial_exit.py's 30/60/100% ladder, which
# is the live path's ladder — the two must agree on WHERE the rungs
# are or the backtest is not testing the live behaviour. Kept as a
# module constant rather than imported so the exit policy stays
# importable without pulling the decision package (and its analysis
# chain) into the backtest engine's hot loop.
DEFAULT_PARTIAL_PROGRESS = (0.30, 0.60, 1.00)


class ExitPolicy:
    """Evaluates one position against one candle.

    Stateless by construction: ``evaluate`` may be called once per
    candle for the life of a position and must produce the same
    answer for the same inputs. The policy does not own the
    position's mutable state (stop level, partials taken); the caller
    passes that in and applies what comes back. That keeps the
    backtest engine and the decision engine symmetric — both already
    own their position state, and neither has to trust the policy
    with it.
    """

    DEFAULT_TP_TRAIL_ACTIVATION_R_MULT = 1.0
    DEFAULT_TP_TRAIL_FRACTION = 0.5

    def __init__(
        self,
        model=None,
        trail_atr_mult=DEFAULT_TRAIL_ATR_MULT,
        trail_r_mult=DEFAULT_TRAIL_R_MULT,
        breakeven_at_r=DEFAULT_BREAKEVEN_AT_R,
        partial_fractions=DEFAULT_PARTIAL_FRACTIONS,
        managed_tp_trail=None,
    ):
        self.model = normalize_model(model)
        self.trail_atr_mult = float(trail_atr_mult)
        self.trail_r_mult = (
            None if trail_r_mult is None else float(trail_r_mult)
        )
        if self.trail_r_mult is not None and self.trail_r_mult <= 0:
            raise ExitPolicyError(
                f"trail_r_mult must be positive, got {trail_r_mult}"
            )
        self.breakeven_at_r = float(breakeven_at_r)
        partial_fractions = tuple(
            float(f) for f in partial_fractions
        )
        total = sum(partial_fractions)
        if abs(total - 1.0) > 1e-9:
            raise ExitPolicyError(
                f"partial fractions sum to {total}, not 1.0"
            )
        if any(f <= 0 for f in partial_fractions):
            raise ExitPolicyError(
                f"partial fractions must all be positive: "
                f"{partial_fractions}"
            )
        self.partial_fractions = partial_fractions
        self.managed_tp_trail = normalize_boolean_or(self, managed_tp_trail)
        # Fail-closed: the engine-side TP trail cannot be less safe than
        # the live path's adaptive_tp trail it is meant to mirror
        # (decision.risk.adaptive_trailing). The live path's property
        # stands at default TP_TRAIL_ACTIVATION_R_MULT=1.5 and
        # TP_TRAIL_ACTIVATION_R_MULT=0.005; this module uses those same
        # tighter defaults:
        #   TP_TRAIL_ACTIVATION_R_MULT_MIN = 0.005
        #   TP_TRAIL_ACTIVATION_R_MULT_DEFAULT = figure * TP_TRAIL_ACTIVATION_R_MULT
        _TP_TRAIL_ACTIVATION_R_MULT_MINIMUM = (
            1.0 * 0.005
            if self.managed_tp_trail else None
        )
        if self.managed_tp_trail and self.model == MANAGED:
            if not (self.trail_tp_activation_r_mult or 0) >= _TP_TRAIL_ACTIVATION_R_MULT_MINIMUM:
                raise ExitPolicyError(
                    "managed_tp_trail can't pass below "
                    f"{_TP_TRAIL_ACTIVATION_R_MULT_MINIMUM=}"
                )

    # ---------------------------------------------------------
    # Construction helpers
    # ---------------------------------------------------------

    @classmethod
    def binary(cls):
        return cls(model=BINARY)

    @classmethod
    def managed(cls, **kwargs):
        return cls(model=MANAGED, **kwargs)

    @classmethod
    def from_env(cls, **kwargs):
        """The policy for this run: model + managed params from the env.

        An explicit kwarg always wins, and an unset variable leaves the
        documented default in place — so this is a no-op for every run
        that does not set the new variables.
        """
        kwargs.setdefault(
            "trail_atr_mult",
            _env_float(TRAIL_MULT_ENV, DEFAULT_TRAIL_ATR_MULT),
        )
        kwargs.setdefault(
            "trail_r_mult",
            _env_optional_float(TRAIL_R_MULT_ENV, DEFAULT_TRAIL_R_MULT),
        )
        kwargs.setdefault(
            "breakeven_at_r",
            _env_float(BREAKEVEN_ENV, DEFAULT_BREAKEVEN_AT_R),
        )
        kwargs.setdefault(
            "partial_fractions",
            _env_fractions(PARTIALS_ENV, DEFAULT_PARTIAL_FRACTIONS),
        )
        return cls(model=current_model(), **kwargs)

    def describe(self):
        """The block recorded in exports + experiment registry."""
        return {
            "exit_model": self.model,
            "trail_atr_mult": (
                self.trail_atr_mult if self.model == MANAGED else None
            ),
            "trail_r_mult": (
                self.trail_r_mult
                if self.model == MANAGED and self.trail_r_mult is not None
                else None
            ),
            "trail_fee_floor_fraction": (
                _fee_floor_fraction()
                if self.model == MANAGED
                else None
            ),
            "breakeven_at_r": (
                self.breakeven_at_r if self.model == MANAGED else None
            ),
            "partial_fractions": (
                list(self.partial_fractions)
                if self.model == MANAGED
                else None
            ),            "managed_tp_trail": (
                self.managed_tp_trail
                if self.model == MANAGED
                else None
            ),
            "trail_tp_activation_r_mult": (
    self.trail_tp_activation_r_mult
    if self.model == MANAGED and self.managed_tp_trail
    else None
),
            "exit_policy_source": "decision.exit_policy",
            "exit_model_env": MODEL_ENV,
            "managed_tp_trail_fraction_": (
                self.managed_tp_trail
                if self.model == MANAGED
                else None
            ),
        }

    def label(self):
        return self.model

    # ---------------------------------------------------------
    # The shared evaluation
    # ---------------------------------------------------------

    def evaluate(
        self,
        *,
        side,
        entry,
        stop_loss,
        take_profit,
        high,
        low,
        close=None,
        atr=None,
        current_stop=None,
        partials_taken=0,
        symbol=None,
    ):
        """Decide what happens to a position on this candle.

        Returns a verdict dict:

            exit            float | None   price to fill at
            reason          str            why
            close_fraction  float          size to close (0 = hold)
            remaining       float          size left after the action
            new_stop        float | None   updated stop, if it improved
            reason_code     str            stable machine token

        ``close_fraction`` and ``remaining`` are fractions of the
        ORIGINAL entry size, so the caller can scale by its own
        quantity without the policy knowing lot sizes. ``remaining
        == 0`` means the position is CLOSED — that is the single
        signal the caller uses to retire it, and it is the only way
        a partial ladder ends: the fractions sum to 1.0, so the last
        rung IS a full exit, and a later candle must not report a
        second one.

        Both models agree on the two things that must never depend
        on a policy choice: the STOP is checked before the TARGET
        (OHLC cannot order them, and assuming the stop first is the
        conservative branch), and the stop may only ever IMPROVE.
        """
        side = str(side or "").upper()
        if side not in ("BUY", "SELL"):
            raise ExitPolicyError(f"side must be BUY/SELL, got {side!r}")

        entry = float(entry)
        stop_loss = float(stop_loss)
        take_profit = float(take_profit)
        high = float(high)
        low = float(low)
        close = float(close if close is not None else high)
        current_stop = (
            stop_loss if current_stop is None else float(current_stop)
        )
        partials_taken = int(partials_taken or 0)

        # ORIGINAL risk, taken once from the stop the position was
        # opened with. Break-even must be measured against the risk
        # the operator actually took, not against the live stop:
        # measuring against a TRAILED stop makes risk shrink every
        # candle, so +1R collapses toward +0 and the break-even rule
        # fires on the first favourable tick — which silently turns
        # MANAGED into "scratch every trade, always".
        initial_risk = abs(entry - stop_loss)

        # Size already closed by earlier partials. The ladder sums to
        # 1.0, so a position that has taken every rung is CLOSED —
        # guard on it before evaluating anything, or the ladder's
        # final rung (which sits on the target) double-closes the
        # position on the next candle.
        remaining = _clean(
            1.0 - sum(self.partial_fractions[:partials_taken])
        )
        if remaining <= 1e-12:
            verdict = _hold(current_stop)
            verdict.update(
                reason="POSITION CLOSED",
                reason_code="closed",
                remaining=0.0,
                partials_taken=partials_taken,
            )
            return verdict

        verdict = _hold(current_stop)
        verdict["remaining"] = remaining

        # ---------------------------------------------------------
        # 1. STOP — always first, in both models.
        # ---------------------------------------------------------

        stop_hit = (
            low <= current_stop if side == "BUY" else high >= current_stop
        )

        # ---------------------------------------------------------
        # 2. Partial ladder — MANAGED only.
        #
        # Checked before the target because the final partial leg
        # sits ON the target; whichever fires first in the candle is
        # unknowable from OHLC, so the conservative order is stop,
        # partials in ascending order, then target.
        # ---------------------------------------------------------

        partial_hit = None
        if self.model == MANAGED:
            partial_hit = self._partial_hit(
                side=side,
                entry=entry,
                take_profit=take_profit,
                high=high,
                low=low,
                partials_taken=partials_taken,
            )

        # ---------------------------------------------------------
        # 3. TARGET.
        # ---------------------------------------------------------

        target_hit = (
            high >= take_profit
            if side == "BUY"
            else low <= take_profit
        )

        if stop_hit:
            verdict.update(
                exit=current_stop,
                reason="STOP LOSS",
                close_fraction=remaining,
                remaining=0.0,
                reason_code="stop",
            )
            return verdict

        if partial_hit is not None:
            level, fraction = partial_hit
            # A rung can only close what is actually left.
            fraction = min(fraction, remaining)
            verdict.update(
                exit=level,
                reason=f"PARTIAL TARGET {partials_taken + 1}",
                close_fraction=fraction,
                remaining=_clean(remaining - fraction),
                reason_code="partial",
                partials_taken=partials_taken + 1,
            )
            # A partial does not end the position; the stop may still
            # improve on the way to the next target.
            return self._with_stop_update(
                verdict,
                side,
                entry,
                close,
                current_stop,
                atr,
                initial_risk,
                symbol,
                take_profit,
            )

        if target_hit:
            verdict.update(
                exit=take_profit,
                reason="TAKE PROFIT",
                close_fraction=remaining,
                remaining=0.0,
                reason_code="target",
            )
            return verdict

        # ---------------------------------------------------------
        # 4. No exit — MANAGED may still tighten the stop.
        # ---------------------------------------------------------

        if self.model == MANAGED:
            return self._with_stop_update(
                verdict,
                side,
                entry,
                close,
                current_stop,
                atr,
                initial_risk,
                symbol,
                take_profit,
            )
        return verdict

    # ---------------------------------------------------------
    # Internals
    # ---------------------------------------------------------

    def _partial_hit(
        self, *, side, entry, take_profit, high, low, partials_taken
    ):
        """First unfilled partial target touched this candle, or None.

        Partial levels are the entry->target distance split by
        DEFAULT_PARTIAL_PROGRESS, mirroring
        decision/execution/partial_exit.py so the two agree on
        WHERE the ladder sits (30% / 60% / 100% of the move).
        """
        if partials_taken >= len(self.partial_fractions):
            return None
        distance = abs(take_profit - entry)
        for index in range(
            partials_taken, len(self.partial_fractions)
        ):
            progress = DEFAULT_PARTIAL_PROGRESS[
                min(index, len(DEFAULT_PARTIAL_PROGRESS) - 1)
            ]
            level = (
                entry + distance * progress
                if side == "BUY"
                else entry - distance * progress
            )
            touched = high >= level if side == "BUY" else low <= level
            if touched:
                return level, self.partial_fractions[index]
        return None

    def _with_stop_update(
        self, verdict, side, entry, close, current_stop, atr, initial_risk,
        symbol, take_profit,
    ):
        """Attach a MANAGED stop improvement, never a worsening."""
        new_stop = self.managed_stop(
            side=side,
            entry=entry,
            close=close,
            current_stop=current_stop,
            atr=atr,
            initial_risk=initial_risk,
            symbol=symbol,
            take_profit=take_profit,
        )
        if new_stop is not None and _improves(side, new_stop, current_stop):
            verdict["new_stop"] = new_stop
            verdict["stop_reason"] = self.stop_reason_code(
                side, entry, new_stop, symbol
            )
        return verdict

    def managed_stop(
        self, *, side, entry, close, current_stop, atr=None,
        initial_risk=None, symbol=None, take_profit=None,
    ):
        """The stop a MANAGED position would carry right now.

        Two rules, applied in order, both strictly one-way:

        - FEE-COVERED STOP at +1R: once the trade has covered its
          INITIAL risk, the stop moves to the first tick that covers
          entry and exit fees. Slippage and funding are not included.
        - TRAILING at ``trail_atr_mult`` x ATR behind the close.

        ``initial_risk`` is the entry-to-original-stop DISTANCE in
        price units (|entry - stop at open|), NOT a stop price. It
        defaults to the distance from the current stop, which is only
        correct when no trailing has happened yet — callers that track
        a position across candles must pass the original, or break-
        even collapses toward the entry as the stop trails.

        Returns None when no rule improves the stop, so a caller can
        assign the result unconditionally without risking a
        LOOSENED stop on a quiet candle.
        """
        entry = float(entry)
        close = float(close)
        current_stop = float(current_stop)
        # The POSITION's own opened-with risk, kept distinct from the
        # current-stop fallback: the R anchor must only bind when the
        # caller passed the real initial risk. Anchoring to the CURRENT
        # stop instead would shrink the trail as it trails — the exact
        # collapse-to-zero trap the break-even rule above documents.
        anchor_risk = (
            abs(float(initial_risk))
            if initial_risk is not None
            else None
        )
        risk = (
            anchor_risk
            if anchor_risk is not None
            else abs(entry - current_stop)
        )
        if risk <= 0:
            # Degenerate geometry (entry == stop): no R to earn, so
            # break-even is the entry itself and only the trail can
            # improve the stop.
            risk = abs(entry - close)

        candidate = None

        # Break-even: at +1R of INITIAL risk, in the trade's favour.
        breakeven_level = (
            entry + risk * self.breakeven_at_r
            if side == "BUY"
            else entry - risk * self.breakeven_at_r
        )
        reached = (
            close >= breakeven_level
            if side == "BUY"
            else close <= breakeven_level
        )
        if reached:
            entry_rate, exit_rate = round_trip_composition(symbol)
            fee_stop = fee_covered_stop_price(
                entry, side, entry_rate, exit_rate, symbol=symbol
            )
            inside_target = (
                take_profit is None
                or (
                    fee_stop < float(take_profit)
                    if side == "BUY"
                    else fee_stop > float(take_profit)
                )
            )
            if inside_target:
                candidate = fee_stop

        # Trail: geometry-anchored when an R multiplier is configured
        # AND the caller passed the position's initial risk — the trail
        # then sits at the same scale as the stop the trade was opened
        # with, on any timeframe. Falls back to the ATR anchor
        # otherwise, which is every historical MANAGED run.
        trail_distance = None
        if (
            self.trail_r_mult is not None
            and anchor_risk is not None
            and anchor_risk > 0
        ):
            trail_distance = anchor_risk * self.trail_r_mult
        if atr is not None and float(atr) > 0:
            atr_trail = float(atr) * self.trail_atr_mult
            trail_distance = (
                atr_trail if trail_distance is None
                else max(trail_distance, atr_trail)
            )

        # Fee-wall floor: never tighten closer to price than the fee
        # leaves worth risking. Only ever WIDENS the distance (a hold
        # is unaffected; a premature exit is what this prevents).
        if trail_distance is not None:
            floor = _fee_floor_fraction() * close
            if floor > 0:
                trail_distance = max(trail_distance, floor)

        if trail_distance is not None:
            trailed = (
                close - trail_distance
                if side == "BUY"
                else close + trail_distance
            )
            if candidate is None or _improves(side, trailed, candidate):
                candidate = trailed

        # A proposal that loosens the stop is not a proposal. Returning
        # it would let a caller that assigns blindly widen a stop on a
        # quiet candle — the one thing a trailing stop must never do.
        if candidate is None or not _improves(side, candidate, current_stop):
            return None
        return candidate

    def stop_reason_code(self, side, entry, new_stop, symbol=None):
        """Which managed rule produced a stop level."""
        entry_rate, exit_rate = round_trip_composition(symbol)
        fee_stop = fee_covered_stop_price(
            entry, side, entry_rate, exit_rate, symbol=symbol
        )
        if abs(float(new_stop) - fee_stop) < 1e-12:
            return "break_even"
        return "trailing"


def _clean(value):
    """Snap float dust to zero.

    1.0 - 0.3 - 0.3 is 0.39999999999999997, and a caller comparing
    ``remaining <= 0.01`` against that noise would occasionally take
    a branch the arithmetic never intended.
    """
    value = float(value)
    if abs(value) < 1e-12:
        return 0.0
    return round(value, 10)


def _hold(current_stop):
    return {
        "exit": None,
        "reason": "HOLD",
        "close_fraction": 0.0,
        "remaining": 1.0,
        "new_stop": None,
        "stop_reason": None,
        "reason_code": "hold",
        "partials_taken": 0,
        "current_stop": current_stop,
    }


def _improves(side, candidate, incumbent):
    """True when ``candidate`` is a strictly tighter stop.

    A BUY's stop rises as it improves; a SELL's falls. Equal is not
    an improvement — returning True there would make the stop drift
    on every candle purely from float noise.
    """
    candidate = float(candidate)
    incumbent = float(incumbent)
    if candidate == incumbent:
        return False
    return candidate > incumbent if side == "BUY" else candidate < incumbent
