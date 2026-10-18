"""The 2026-10-03 S-2a verdict for the 09-29/30 reversion cohort.

These tests exist to stop a specific, already-happened regression: the
cohort's zero-trade record was written up as "structurally fee-blocked,
not signal-blocked" and sat in the ledger as a settled verdict for
rounds. It was not settled, and it was not even true. Round 8.1 bug 2
found the ports were registered under per-symbol config keys while every
gate lookup strips the prefix first, so `is_strategy_enabled` returned
False and the engines were never evaluated on any leg in any round.

Three things are pinned here:

1. the verdict is HELD, and it is a distinct state from both RETIRE and
   KEEP — the cohort has never cleared a gate, and it is not retired;
2. the roster wiring actually works, i.e. the keying bug cannot silently
   return (this is the bug that caused the whole misdiagnosis);
3. the hold is currently unable to collect its own evidence, which is a
   known OPEN trap rather than a settled state. If someone re-enables
   the engines on one mode, this test says so loudly instead of letting
   the hold quietly become an indefinite retirement.
"""

from config.strategy_config import (
    HELD_PENDING_MAKER_EVIDENCE,
    RETIRED_STRATEGIES,
    STRATEGY_CONFIG,
)
from decision.strategy_gates import (
    INSUFFICIENT,
    RETIRE,
    evaluate_gates,
)
from strategy.registry import base_strategy_name

COHORT = {
    "RSI Reversion",
    "VWAP Band Scalp",
    "BB RSI Reversion",
    "Keltner Squeeze",
}


def test_cohort_is_held_and_the_hold_is_recorded():
    assert set(HELD_PENDING_MAKER_EVIDENCE) == COHORT


def test_held_cohort_is_not_silently_retired():
    """A hold is its own state. Overlapping the retirement ledger would
    retire the cohort without a measured verdict, which is exactly the
    move this verdict was written to refuse."""
    assert not (set(HELD_PENDING_MAKER_EVIDENCE) & set(RETIRED_STRATEGIES))


def test_gates_refuse_a_verdict_on_this_cohort_evidence():
    """The reason RETIRE was not available: n=0 is below the
    pre-registered sample floor, so the ladder returns INSUFFICIENT
    rather than a verdict. Pinned so nobody 'resolves' the hold by
    re-running the gate and reading a verdict out of a zero."""
    report = evaluate_gates({"trades": 0})
    assert report["verdict"] == INSUFFICIENT
    assert report["verdict"] != RETIRE
    assert report["violated"] == []


def test_reversion_ports_are_keyed_by_shared_base_name():
    """Round 8.1 bug 2, regression-pinned.

    Gate lookups run through `base_strategy_name`, so a config key that
    keeps the per-symbol prefix matches nothing and the engine is
    silently dropped from every leg. Each port must therefore be keyed
    in config under the base name, never as "<SYMBOL> <Name>".
    """
    for symbol in ("BTCUSD", "ETHUSD"):
        enabled = STRATEGY_CONFIG[symbol]["enabled"]
        for name in COHORT:
            assert name in enabled, f"{name} missing from {symbol} enabled"
            assert base_strategy_name(name) == name


def test_reversion_ports_keep_their_confidence_floors():
    """Retiring or holding does not discard tuning: a re-enable must not
    need re-tuning from scratch (same standard the Liquidity Sweep
    retirement followed)."""
    for symbol in ("BTCUSD", "ETHUSD"):
        floors = STRATEGY_CONFIG[symbol]["min_confidence"]
        for name in COHORT:
            assert name in floors, f"{name} lost its floor on {symbol}"
            assert floors[name] < 70, (
                f"{name} floor {floors[name]} on {symbol} is at/over the "
                "hardcoded 70 wall that bug 3 had to remove"
            )


def test_the_hold_can_now_collect_its_own_evidence():
    """The S-2a re-enable, pinned — 2026-10-03.

    This test used to assert the OPEN TRAP: all four held engines were
    mode_disabled on BOTH modes, so the hold could never reach the n>=20
    any verdict requires. That was the reason the verdict was a hold
    rather than a retirement, and the reason re-enabling was the next
    step.

    The re-enable has now landed: the four ports are OFF the SCALP
    disabled lists on both symbols, so a scalp leg will actually
    evaluate them and the cohort can earn a real verdict.

    Pinned deliberately. If this starts failing, someone has re-disabled
    them — and the reason needs to be written down here, because
    "disabled and gathering no evidence" is indistinguishable from
    "retired" to anyone reading the roster later.
    """
    for symbol in ("BTCUSD", "ETHUSD"):
        disabled = STRATEGY_CONFIG[symbol].get("mode_disabled", {})
        scalp_off = set(disabled.get("SCALP", [])) & COHORT
        assert not scalp_off, (
            f"{sorted(scalp_off)} are mode_disabled on {symbol} SCALP "
            "again. If that is deliberate, record WHY here: the cohort "
            "needs n>=20 trades to earn a verdict, and while it is "
            "disabled it cannot earn one."
        )


def test_the_gate_actually_admits_the_ports_on_scalp():
    """End-to-end proof, not just config shape.

    Reading STRATEGY_CONFIG directly only proves the lists were edited.
    This goes through the function every real caller uses,
    `is_strategy_enabled`, which is where the round-8 keying bug lived.
    A test that only inspects config would have PASSED while the cohort
    was invisible — that is precisely the failure mode being guarded
    against, so the gate itself must be exercised.
    """
    from config.strategy_config import is_strategy_enabled

    for symbol in ("BTCUSD", "ETHUSD"):
        for name in sorted(COHORT):
            # Signature is (symbol, strategy_name, trade_mode). Getting
            # this order wrong looks exactly like "the gate refuses the
            # port" and cost one debugging round here.
            assert is_strategy_enabled(symbol, name, "SCALP"), (
                f"{name} is still refused on {symbol} SCALP by the real "
                "gate — the config looks right but the engines are "
                "invisible, which is the round-8 bug all over again"
            )
            assert not is_strategy_enabled(symbol, name, "SWING"), (
                f"{name} must stay disabled on {symbol} SWING"
            )


    """The re-enable must stay narrow. Two things it must NOT do:

    1. re-enable the ports on SWING — they are scalp-only by design
       (1R targets on 5m-ATR stops), and the round-7 swing evidence on
       the sibling VWAP Reversion was a 95% regime-gate kill rate;
    2. disturb the round-7 SCALP unit suspension for everyone else.
       That decision is separate and was not part of this verdict.
    """
    for symbol in ("BTCUSD", "ETHUSD"):
        disabled = STRATEGY_CONFIG[symbol].get("mode_disabled", {})

        swing_off = set(disabled.get("SWING", [])) & COHORT
        assert swing_off == COHORT, (
            f"{symbol}: the ports must stay off SWING, "
            f"missing {sorted(COHORT - swing_off)}"
        )

        # The round-7 losers must still be suspended on SCALP. If any of
        # these are live again, the re-enable leaked.
        #
        # VWAP Reversion left this set on 2026-10-14, and it is a recorded
        # narrowing rather than a weakening: the 2026-10-10 "P3 RE-ENABLE"
        # change (commit ed99add) deliberately put VWAP Reversion and RSI
        # Reversion live on BTCUSD SCALP. This guard was written six days
        # earlier (2026-10-04), so it was pinning a state a later decision
        # had already replaced. The name is dropped from `still_suspended`
        # AND asserted positively below, so this test still states what the
        # roster IS rather than only what it is not.
        still_suspended = {
            "MACD Momentum",
            "Donchian Breakout",
            "Squeeze Breakout",
            "ADX Pullback",
            "Breakout",
            "Range",
            "FVG",
        }
        scalp_off = set(disabled.get("SCALP", []))
        assert still_suspended <= scalp_off, (
            f"{symbol}: round-7 SCALP suspension was weakened — "
            f"{sorted(still_suspended - scalp_off)} are live again"
        )

        if symbol == "BTCUSD":
            # The 2026-10-10 P3 re-enable, pinned positively: both are
            # live on BTCUSD SCALP by decision, not by leak. Without
            # this, dropping them from `still_suspended` would only
            # remove a claim rather than replace it with the real one.
            for live_by_decision in ("VWAP Reversion", "RSI Reversion"):
                assert live_by_decision not in scalp_off, (
                    f"{live_by_decision} was re-disabled on {symbol} SCALP;"
                    " the 2026-10-10 decision must be overturned on the"
                    " record, not by a config edit alone"
                )

