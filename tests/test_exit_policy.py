"""Tests for decision/exit_policy.py — the shared BINARY/MANAGED policy.

The load-bearing test is
``test_binary_policy_reproduces_the_backtest_engines_original_exit_check``:
``binary`` replaced an inlined block in backtest_engine.py, and every
export in data/backtests/ was produced under it. Any behavioural drift
makes nine rounds of evidence incomparable, so this is checked as a
differential over randomised geometry rather than a handful of
hand-picked candles.
"""

import random

import pytest

from decision.exit_policy import (
    BINARY,
    MANAGED,
    ExitPolicy,
    ExitPolicyError,
    current_model,
    normalize_model,
)
from decision.risk.fee_wall import (
    fee_covered_stop_price,
    round_trip_composition,
)


# -------------------------------------------------------------
# The equivalence that matters
# -------------------------------------------------------------

def _original_check_exit(position, candle):
    """backtest_engine._check_exit, copied verbatim before the refactor."""
    side = position["side"]
    sl = position["stop_loss"]
    tp = position["take_profit"]
    high = candle["high"]
    low = candle["low"]

    sl_hit = low <= sl if side == "BUY" else high >= sl
    tp_hit = high >= tp if side == "BUY" else low <= tp

    if sl_hit:
        return {"exit": sl, "reason": "STOP LOSS"}
    if tp_hit:
        return {"exit": tp, "reason": "TAKE PROFIT"}
    return None


def test_binary_policy_reproduces_the_backtest_engines_original_exit_check():
    """Differential test: 20k random geometries, zero drift allowed.

    The conservative "both levels touched -> stop first" branch is
    load-bearing: OHLC cannot order the two touches, and assuming the
    favourable one would inflate every backtest result.
    """
    policy = ExitPolicy.binary()
    rng = random.Random(20261002)

    for _ in range(20_000):
        side = rng.choice(["BUY", "SELL"])
        entry = rng.uniform(90.0, 110.0)
        if side == "BUY":
            stop = entry * rng.uniform(0.99, 0.999)
            target = entry * rng.uniform(1.001, 1.02)
        else:
            stop = entry * rng.uniform(1.001, 1.01)
            target = entry * rng.uniform(0.98, 0.999)

        low_bound, high_bound = min(stop, target), max(stop, target)
        high = rng.uniform(low_bound, high_bound) * rng.uniform(0.999, 1.002)
        low = rng.uniform(low_bound, high_bound) * rng.uniform(0.998, 1.001)

        original = _original_check_exit(
            {"side": side, "stop_loss": stop, "take_profit": target},
            {"high": high, "low": low},
        )
        verdict = policy.evaluate(
            side=side,
            entry=entry,
            stop_loss=stop,
            take_profit=target,
            high=high,
            low=low,
            close=high,
        )

        if original is None:
            assert verdict["exit"] is None
            assert verdict["close_fraction"] == 0.0
            assert verdict["remaining"] == 1.0
            assert verdict["reason_code"] == "hold"
        else:
            assert verdict["exit"] == original["exit"]
            assert verdict["reason"] == original["reason"]
            # A binary exit closes the whole position: everything that
            # was open is closed and nothing is left.
            assert verdict["close_fraction"] == 1.0
            assert verdict["remaining"] == 0.0


def test_binary_never_touches_the_stop():
    """BINARY is stop/target only — no trailing, no break-even."""
    policy = ExitPolicy.binary()
    verdict = policy.evaluate(
        side="BUY",
        entry=100.0,
        stop_loss=98.0,
        take_profit=104.0,
        high=101.0,
        low=100.5,
        close=101.0,
        atr=2.0,
    )
    assert verdict["new_stop"] is None
    assert verdict["current_stop"] == 98.0


def test_default_model_is_binary():
    """Every historical export assumed binary; the flag must not move it."""
    assert current_model() == BINARY
    assert normalize_model() == BINARY
    assert ExitPolicy().model == BINARY


# -------------------------------------------------------------
# Model selection
# -------------------------------------------------------------

def test_env_var_selects_the_model(monkeypatch):
    monkeypatch.setenv("AEGIS_EXIT_MODEL", "managed")
    assert current_model() == MANAGED
    assert ExitPolicy.from_env().model == MANAGED
    monkeypatch.setenv("AEGIS_EXIT_MODEL", "binary")
    assert current_model() == BINARY


def test_unknown_env_model_raises_rather_than_silently_defaulting(monkeypatch):
    """A typo must not quietly fall back to binary and lie about it."""
    monkeypatch.setenv("AEGIS_EXIT_MODEL", "trailing")
    with pytest.raises(ExitPolicyError):
        current_model()


def test_rejects_unknown_explicit_model():
    with pytest.raises(ExitPolicyError):
        ExitPolicy(model="magic")


def test_describe_records_the_model():
    block = ExitPolicy.managed().describe()
    assert block["exit_model"] == MANAGED
    assert block["trail_atr_mult"] == 1.2
    assert block["partial_fractions"] == [0.30, 0.30, 0.40]
    assert ExitPolicy.binary().describe()["trail_atr_mult"] is None


# -------------------------------------------------------------
# MANAGED behaviour
# -------------------------------------------------------------

def test_managed_trails_and_breaks_even_then_closes_the_ladder():
    policy = ExitPolicy.managed()
    entry, stop, target = 100.0, 98.0, 104.0
    current_stop, partials = stop, 0
    seen = []

    candles = [
        (100.2, 99.8),
        (101.0, 100.5),
        (101.5, 101.2),
        (103.0, 102.5),
        (104.2, 103.8),
    ]
    for high, low in candles:
        verdict = policy.evaluate(
            side="BUY",
            entry=entry,
            stop_loss=stop,
            take_profit=target,
            high=high,
            low=low,
            close=low,
            atr=1.0,
            current_stop=current_stop,
            partials_taken=partials,
        )
        seen.append(verdict["reason_code"])
        if verdict["new_stop"] is not None:
            current_stop = verdict["new_stop"]
        if verdict["reason_code"] == "partial":
            partials = verdict["partials_taken"]
        if verdict["remaining"] == 0.0:
            break

    assert "partial" in seen
    assert seen[-1] == "partial"
    # The ladder sums to 1.0, so the last rung closes the position.
    assert sum(ExitPolicy.managed().partial_fractions) == pytest.approx(1.0)


def test_managed_never_double_closes_after_the_ladder_is_done():
    """After the final rung the position is gone; no phantom exit."""
    policy = ExitPolicy.managed()
    verdict = policy.evaluate(
        side="BUY",
        entry=100.0,
        stop_loss=98.0,
        take_profit=104.0,
        high=110.0,
        low=109.0,
        close=109.0,
        atr=1.0,
        current_stop=102.0,
        partials_taken=3,
    )
    assert verdict["reason_code"] == "closed"
    assert verdict["exit"] is None
    assert verdict["close_fraction"] == 0.0


def test_managed_stop_never_worsens():
    policy = ExitPolicy.managed()
    for close in (99.0, 100.0, 101.0, 103.0, 105.0):
        proposed = policy.managed_stop(
            side="BUY",
            entry=100.0,
            close=close,
            current_stop=99.0,
            atr=1.0,
            initial_risk=2.0,
        )
        if proposed is not None:
            assert proposed > 99.0, "a BUY stop may only rise"
        # A quiet candle must return None rather than a looser stop.
        assert proposed is None or proposed >= 99.0


def test_managed_break_even_uses_initial_risk_not_the_trailed_stop():
    """The trap: measuring R against a trailed stop collapses +1R to +0.

    With a trailed stop just under entry, R is tiny, so break-even
    fires on any favourable tick and MANAGED degenerates into
    "scratch every trade, always".
    """
    policy = ExitPolicy.managed()
    entry = 100.0
    # Trailed to 99.8; the naive risk is 0.2, so +1R would be 100.2.
    trailing_stop = 99.8
    close = 100.3  # above the naive 100.2, below the true 102.0

    naive = policy.managed_stop(
        side="BUY", entry=entry, close=close,
        current_stop=trailing_stop, atr=None,
    )
    assert naive == fee_covered_stop_price(
        entry, "BUY", *round_trip_composition()
    )

    correct = policy.managed_stop(
        side="BUY", entry=entry, close=close,
        current_stop=trailing_stop, atr=None,
        initial_risk=2.0,  # the ORIGINAL entry-to-stop distance
    )
    assert correct is None, (
        "at +0.15R of a 2.0R trade, break-even must NOT fire yet"
    )


def test_managed_break_even_fires_at_a_full_r_of_initial_risk():
    policy = ExitPolicy.managed()
    stop = policy.managed_stop(
        side="BUY",
        entry=100.0,
        close=102.0,  # exactly +1R on a 2.0R trade
        current_stop=99.0,  # still below entry, so a fee stop improves
        atr=None,
        initial_risk=2.0,
    )
    assert stop == fee_covered_stop_price(
        100.0, "BUY", *round_trip_composition()
    )


def test_break_even_never_loosens_a_stop_already_in_profit():
    """A stop already above entry must not be pulled back to entry.

    Break-even is "move the stop TO entry", which is an improvement
    only while the stop sits on the losing side. Once trailing has
    pushed a BUY's stop above entry, moving it down to entry would
    widen the risk on a winning trade — the policy returns None
    instead, so the caller leaves the tighter stop alone.
    """
    policy = ExitPolicy.managed()
    assert policy.managed_stop(
        side="BUY",
        entry=100.0,
        close=103.0,
        current_stop=101.0,  # already in profit
        atr=None,
        initial_risk=2.0,
    ) is None
    assert policy.managed_stop(
        side="SELL",
        entry=100.0,
        close=97.0,
        current_stop=99.0,  # already in profit
        atr=None,
        initial_risk=2.0,
    ) is None


def test_managed_stop_holds_for_a_sell_symmetrically():
    policy = ExitPolicy.managed()
    stop = policy.managed_stop(
        side="SELL",
        entry=100.0,
        close=98.0,  # -1R on a 2.0R trade
        current_stop=101.0,  # above entry, so a fee stop improves
        atr=None,
        initial_risk=2.0,
    )
    assert stop == fee_covered_stop_price(
        100.0, "SELL", *round_trip_composition()
    )


def test_managed_partial_targets_sit_on_the_live_path_ladder():
    """30 / 60 / 100% of the entry->target distance, as partial_exit.py."""
    policy = ExitPolicy.managed()
    entry, target = 100.0, 110.0
    # First rung: 30% of the 10-point move = 103.0
    verdict = policy.evaluate(
        side="BUY",
        entry=entry,
        stop_loss=95.0,
        take_profit=target,
        high=103.5,
        low=102.0,
        close=103.0,
        atr=None,
        current_stop=95.0,
        partials_taken=0,
    )
    assert verdict["reason_code"] == "partial"
    assert verdict["exit"] == pytest.approx(103.0)
    assert verdict["close_fraction"] == pytest.approx(0.30)


def test_partial_closes_report_the_remaining_size():
    policy = ExitPolicy.managed()
    # Second rung: 60% of the 10-point move = 106.0, reached here.
    verdict = policy.evaluate(
        side="BUY",
        entry=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        high=106.5,
        low=105.0,
        close=106.0,
        atr=None,
        current_stop=95.0,
        partials_taken=1,
    )
    assert verdict["reason_code"] == "partial"
    assert verdict["close_fraction"] == pytest.approx(0.30)
    assert verdict["remaining"] == pytest.approx(0.40)
    # Float dust (1.0-0.3-0.3) must not leak into the reported size.
    assert verdict["remaining"] == round(verdict["remaining"], 10)


def test_stop_beats_target_when_both_are_touched():
    """The conservative branch: OHLC cannot order the two touches."""
    policy = ExitPolicy.managed()
    verdict = policy.evaluate(
        side="BUY",
        entry=100.0,
        stop_loss=98.0,
        take_profit=104.0,
        high=105.0,
        low=97.0,
        close=101.0,
        atr=None,
        current_stop=98.0,
    )
    assert verdict["reason_code"] == "stop"
    assert verdict["exit"] == 98.0


def test_managed_trailed_stop_catches_a_reversal_the_binary_would_hold():
    """The whole point of MANAGED: the trail exits where binary waits."""
    policy = ExitPolicy.managed()
    entry, stop = 100.0, 98.0
    trailed = policy.managed_stop(
        side="BUY", entry=entry, close=101.0,
        current_stop=99.5, atr=1.0, initial_risk=2.0,
    )
    # Trailed to close - 1.2*ATR = 99.8
    assert trailed == pytest.approx(99.8)
    verdict = policy.evaluate(
        side="BUY",
        entry=entry,
        stop_loss=stop,
        take_profit=110.0,
        high=101.0,
        low=99.4,  # below the trailed stop (99.5), above the original (98)
        close=99.9,
        atr=1.0,
        current_stop=99.5,
    )
    assert verdict["reason_code"] == "stop"
    assert verdict["exit"] == pytest.approx(99.5)


# -------------------------------------------------------------
# Guards
# -------------------------------------------------------------

def test_rejects_unknown_side():
    with pytest.raises(ExitPolicyError):
        ExitPolicy.binary().evaluate(
            side="FLAT", entry=100.0, stop_loss=98.0, take_profit=104.0,
            high=101.0, low=99.0,
        )


def test_rejects_partial_fractions_that_do_not_sum_to_one():
    with pytest.raises(ExitPolicyError):
        ExitPolicy(partial_fractions=(0.5, 0.3, 0.3))


def test_rejects_non_positive_partial_fractions():
    with pytest.raises(ExitPolicyError):
        ExitPolicy(partial_fractions=(0.0, 0.5, 0.5))


def test_policy_is_stateless_across_calls():
    """Same inputs -> same answer, however many candles preceded it."""
    policy = ExitPolicy.managed()
    kwargs = dict(
        side="BUY", entry=100.0, stop_loss=98.0, take_profit=104.0,
        high=101.0, low=100.0, close=100.5, atr=1.0,
        current_stop=99.0,
    )
    first = policy.evaluate(**kwargs)
    policy.evaluate(
        side="SELL", entry=50.0, stop_loss=51.0, take_profit=48.0,
        high=51.5, low=47.0, close=48.0, atr=0.5,
    )
    assert policy.evaluate(**kwargs) == first


# -------------------------------------------------------------
# Geometry-anchored trail + fee-wall floor (2026-10-10)
#
# The tuned 30d XRP A/B lost money with the trail anchored to the 1m
# ATR14 the backtest engine passes (docs/XRP_EXIT_VERDICT_2026_10_10):
# ~1.2 x 1m-ATR is barely half the 2.2 x 5m-ATR stop the trade was
# opened with, so the trail cut winners at 22.7% WR. The R anchor
# ties the trail to the position's OWN initial risk instead, and the
# fee-wall floor stops the trail tightening inside the distance the
# round-trip fee is worth.
# -------------------------------------------------------------


def test_r_anchor_trails_by_initial_risk_not_the_atr():
    """With trail_r_mult set, the trail distance is risk x mult — the
    same geometry the stop was built from, whatever the ATR says."""
    policy = ExitPolicy.managed(trail_r_mult=1.0, trail_atr_mult=1.2)
    trailed = policy.managed_stop(
        side="BUY", entry=100.0, close=104.0,
        current_stop=98.0, atr=0.1,   # ATR anchor would say 99.98
        initial_risk=2.0,             # R anchor says 102.0
    )
    assert trailed == pytest.approx(102.0)


def test_r_anchor_falls_back_to_the_atr_when_no_risk_is_given():
    """initial_risk missing -> the ATR anchor is authoritative, exactly
    as every historical MANAGED run behaved."""
    policy = ExitPolicy.managed(trail_r_mult=1.0, trail_atr_mult=1.2)
    trailed = policy.managed_stop(
        side="BUY", entry=100.0, close=104.0,
        current_stop=98.0, atr=1.0, initial_risk=None,
    )
    assert trailed == pytest.approx(102.8)  # 104 - 1.2


def test_default_policy_has_no_r_anchor():
    """Unset = bit-identical to every historical MANAGED run."""
    assert ExitPolicy.managed().trail_r_mult is None
    assert ExitPolicy.managed().describe()["trail_r_mult"] is None


def test_env_selects_the_r_anchor(monkeypatch):
    monkeypatch.setenv("AEGIS_TRAIL_R_MULT", "1.5")
    monkeypatch.setenv("AEGIS_EXIT_MODEL", "managed")
    try:
        policy = ExitPolicy.from_env()
        assert policy.trail_r_mult == pytest.approx(1.5)
        assert policy.describe()["trail_r_mult"] == pytest.approx(1.5)
    finally:
        monkeypatch.delenv("AEGIS_TRAIL_R_MULT", raising=False)
        monkeypatch.delenv("AEGIS_EXIT_MODEL", raising=False)


def test_binary_exports_never_claim_the_r_anchor(monkeypatch):
    """A BINARY export must not record managed anchors it never
    applies — the export block is the comparison's evidence."""
    monkeypatch.setenv("AEGIS_TRAIL_R_MULT", "1.5")
    try:
        policy = ExitPolicy.from_env()  # model unset -> BINARY
        assert policy.model == "binary"
        assert policy.describe()["trail_r_mult"] is None
    finally:
        monkeypatch.delenv("AEGIS_TRAIL_R_MULT", raising=False)


def test_rejects_non_positive_r_mult():
    with pytest.raises(ExitPolicyError):
        ExitPolicy.managed(trail_r_mult=0.0)


def test_the_trail_never_tightens_inside_the_fee_wall():
    """The floor: a trailed stop closer to price than the fee wall
    leaves remaining risk smaller than the round-trip fee — every
    later stop-out pays more to exit than the distance it protected.

    XRP geometry: close 1.49, floor 0.472% -> 0.00703. An ATR trail
    of 1.2 x 0.001 = 0.0012 would sit INSIDE the wall; the floor must
    widen it.
    """
    from decision.risk.fee_wall import min_stop_fraction

    floor_fraction = min_stop_fraction()
    policy = ExitPolicy.managed(trail_atr_mult=1.2)
    close = 1.49
    trailed = policy.managed_stop(
        side="BUY", entry=close, close=close,
        current_stop=close * (1 - floor_fraction * 3),
        atr=0.001, initial_risk=close * floor_fraction * 2,
    )
    assert trailed is not None
    distance = close - trailed
    assert distance >= floor_fraction * close - 1e-12, (
        f"trail sat {distance / close * 100:.4f}% from price, "
        f"inside the {floor_fraction * 100:.4f}% fee wall"
    )


def test_the_fee_floor_can_only_widen_never_shorten():
    """A trail already outside the wall is untouched by it — the floor
    is a floor, not a new trail distance."""
    policy = ExitPolicy.managed(trail_atr_mult=1.2)
    # close 100, ATR 1.0 -> trail distance 1.2 (1.2% >> 0.472% wall)
    without_floor = policy.managed_stop(
        side="BUY", entry=100.0, close=100.0,
        current_stop=97.0, atr=1.0, initial_risk=2.0,
    )
    assert without_floor == pytest.approx(98.8)


def test_the_floor_never_moves_the_break_even_rule():
    """The fee-covered stop stays separate from the trailing distance."""
    policy = ExitPolicy.managed(trail_atr_mult=1.2)
    stop = policy.managed_stop(
        side="BUY", entry=100.0, close=103.0,
        current_stop=99.0, atr=5.0, initial_risk=1.0,
    )
    assert stop == pytest.approx(
        fee_covered_stop_price(100.0, "BUY", *round_trip_composition())
    )

def test_describe_records_the_fee_floor_for_managed_runs():
    block = ExitPolicy.managed().describe()
    assert block["trail_fee_floor_fraction"] is not None
    assert block["trail_fee_floor_fraction"] > 0
    # Binary exports must not claim a floor they never apply.
    assert ExitPolicy.binary().describe()[
        "trail_fee_floor_fraction"
    ] is None
