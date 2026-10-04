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

# Exit models.
BINARY = "binary"
MANAGED = "managed"

VALID_MODELS = (BINARY, MANAGED)
DEFAULT_MODEL = BINARY

MODEL_ENV = "AEGIS_EXIT_MODEL"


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
DEFAULT_BREAKEVEN_AT_R = 1.0       # move stop to entry at +1R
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

    def __init__(
        self,
        model=None,
        trail_atr_mult=DEFAULT_TRAIL_ATR_MULT,
        breakeven_at_r=DEFAULT_BREAKEVEN_AT_R,
        partial_fractions=DEFAULT_PARTIAL_FRACTIONS,
    ):
        self.model = normalize_model(model)
        self.trail_atr_mult = float(trail_atr_mult)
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
        return cls(model=current_model(), **kwargs)

    def describe(self):
        """The block recorded in exports + experiment registry."""
        return {
            "exit_model": self.model,
            "trail_atr_mult": (
                self.trail_atr_mult if self.model == MANAGED else None
            ),
            "breakeven_at_r": (
                self.breakeven_at_r if self.model == MANAGED else None
            ),
            "partial_fractions": (
                list(self.partial_fractions)
                if self.model == MANAGED
                else None
            ),
            "exit_policy_source": "decision.exit_policy",
            "exit_model_env": MODEL_ENV,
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
        self, verdict, side, entry, close, current_stop, atr, initial_risk
    ):
        """Attach a MANAGED stop improvement, never a worsening."""
        new_stop = self.managed_stop(
            side=side,
            entry=entry,
            close=close,
            current_stop=current_stop,
            atr=atr,
            initial_risk=initial_risk,
        )
        if new_stop is not None and _improves(side, new_stop, current_stop):
            verdict["new_stop"] = new_stop
            verdict["stop_reason"] = self.stop_reason_code(
                side, entry, new_stop
            )
        return verdict

    def managed_stop(
        self, *, side, entry, close, current_stop, atr=None,
        initial_risk=None,
    ):
        """The stop a MANAGED position would carry right now.

        Two rules, applied in order, both strictly one-way:

        - BREAK-EVEN at +1R: once the trade has covered its INITIAL
          risk, the stop cannot go below entry. This is the rule that
          converts a win into a scratch instead of a loss — the fee
          wall means a scratch is a small loss, not free, and that is
          priced in where it is applied, not here.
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
        risk = (
            abs(float(initial_risk))
            if initial_risk is not None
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
            candidate = entry

        # Trail: 1.2 ATR behind the close.
        if atr is not None and float(atr) > 0:
            trail = float(atr) * self.trail_atr_mult
            trailed = (
                close - trail if side == "BUY" else close + trail
            )
            if candidate is None or _improves(side, trailed, candidate):
                candidate = trailed

        # A proposal that loosens the stop is not a proposal. Returning
        # it would let a caller that assigns blindly widen a stop on a
        # quiet candle — the one thing a trailing stop must never do.
        if candidate is None or not _improves(side, candidate, current_stop):
            return None
        return candidate

    def stop_reason_code(self, side, entry, new_stop):
        """Which managed rule produced a stop level."""
        if abs(float(new_stop) - float(entry)) < 1e-12:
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
