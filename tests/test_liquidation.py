"""Liquidation proximity (2026-10-02).

AEGIS had no liquidation model at all. At 150x that is the whole risk:
the liquidation price, not the stop, is the real exit.

The central finding these tests pin: at 150x with a realistic
maintenance margin, the position is liquidated AT ENTRY, and long
before any stop can fire. High leverage and a stop wide enough to
clear the fee wall are mutually exclusive.
"""

import os

import pytest

from decision.risk.liquidation import (
    DEFAULT_MMR,
    SAFETY_BUFFER,
    check_entry,
    liquidation_distance_fraction,
    liquidation_price,
    maintenance_margin_rate,
    safe_leverage_for_stop,
    verify_margin_rate_note,
)

BTC = 86_400.0
STOP_FRAC = 0.0048   # the scalp fee-wall floor


# ---------------------------------------------------------------
# The model
# ---------------------------------------------------------------


def test_long_liquidation_is_below_entry_and_short_above():
    long_liq = liquidation_price("BUY", BTC, 20, mmr=0.005)
    short_liq = liquidation_price("SELL", BTC, 20, mmr=0.005)
    assert long_liq < BTC
    assert short_liq > BTC


def test_liquidation_moves_closer_as_leverage_rises():
    distances = [
        liquidation_distance_fraction(lev, mmr=0.005)
        for lev in (5, 10, 25, 50)
    ]
    assert distances == sorted(distances, reverse=True)


def test_high_leverage_can_be_liquidated_at_entry():
    """1/L below the maintenance margin means there is no price at
    which the position survives. Must report that, not a negative
    distance that would silently read as 'safe'."""
    distance = liquidation_distance_fraction(150, mmr=DEFAULT_MMR)
    assert distance == 0.0
    liq = liquidation_price("BUY", BTC, 150, mmr=DEFAULT_MMR)
    assert liq == pytest.approx(BTC)


def test_invalid_leverage_returns_none_not_a_crash():
    assert liquidation_distance_fraction(0) is None
    assert liquidation_price("BUY", BTC, 0) is None


# ---------------------------------------------------------------
# The leverage ceiling — the decision-relevant number
# ---------------------------------------------------------------


def test_stop_of_point_four_eight_percent_caps_leverage_around_68x():
    ceiling = safe_leverage_for_stop(STOP_FRAC, mmr=DEFAULT_MMR)
    assert 60 < ceiling < 75, f"ceiling moved unexpectedly: {ceiling}"


def test_wider_stop_forces_lower_leverage():
    """Inverse relationship, and the reason the two goals conflict."""
    ceilings = [
        safe_leverage_for_stop(s, mmr=DEFAULT_MMR)
        for s in (0.0025, 0.005, 0.010)
    ]
    assert ceilings == sorted(ceilings, reverse=True)


def test_a_stop_too_wide_to_survive_at_one_x_is_reported_unset():
    """A stop wider than the maintenance requirement is unsafe even
    unlevered. Returning a number nobody should trade at would be
    worse than returning None."""
    assert safe_leverage_for_stop(0.95, mmr=DEFAULT_MMR) is None


# ---------------------------------------------------------------
# check_entry — the hard veto
# ---------------------------------------------------------------


def test_entry_passes_when_the_stop_sits_inside_liquidation():
    verdict = check_entry("BUY", BTC, BTC * (1 - STOP_FRAC), 20)
    assert verdict["passed"] is True
    assert verdict["reasons"] == []
    assert verdict["liquidation_price"] < BTC


def test_entry_is_refused_when_liquidation_comes_first():
    verdict = check_entry("BUY", BTC, BTC * (1 - STOP_FRAC), 150)
    assert verdict["passed"] is False
    assert verdict["reasons"], "a refusal must say why"


def test_refusal_explains_the_conflict_in_numbers():
    verdict = check_entry("BUY", BTC, BTC * (1 - STOP_FRAC), 100)
    text = " ".join(verdict["reasons"])
    assert "buffer" in text
    assert str(SAFETY_BUFFER) in text


def test_verdict_carries_the_ceiling_so_a_caller_can_self_limit():
    verdict = check_entry("BUY", BTC, BTC * (1 - STOP_FRAC), 20)
    assert verdict["safe_leverage_ceiling"] is not None
    assert verdict["safe_leverage_ceiling"] > 20


def test_short_side_is_checked_mirrored():
    passed = check_entry("SELL", BTC, BTC * (1 + STOP_FRAC), 20)
    refused = check_entry("SELL", BTC, BTC * (1 + STOP_FRAC), 150)
    assert passed["passed"] is True
    assert refused["passed"] is False


# ---------------------------------------------------------------
# Honesty about the maintenance margin
# ---------------------------------------------------------------


def test_default_rate_is_flagged_as_unverified(monkeypatch):
    """The MMR in use is a DEFAULT until someone checks Delta's tier
    schedule. That must be visible, not silently assumed."""
    monkeypatch.delenv("AEGIS_MAINTENANCE_MARGIN", raising=False)
    assert verify_margin_rate_note() is False
    verdict = check_entry("BUY", BTC, BTC * (1 - STOP_FRAC), 20)
    assert verdict["mmr_verified"] is False


def test_env_supplied_rate_counts_as_verified(monkeypatch):
    monkeypatch.setenv("AEGIS_MAINTENANCE_MARGIN", "0.005")
    assert maintenance_margin_rate() == 0.005
    assert verify_margin_rate_note() is True


def test_explicit_argument_counts_as_verified():
    assert verify_margin_rate_note(0.005) is True


def test_a_nonsense_env_rate_falls_back_to_the_default(monkeypatch):
    for bad in ("", "abc", "-1", "5"):
        monkeypatch.setenv("AEGIS_MAINTENANCE_MARGIN", bad)
        assert maintenance_margin_rate() == DEFAULT_MMR
    monkeypatch.delenv("AEGIS_MAINTENANCE_MARGIN", raising=False)


def test_check_entry_survives_bad_inputs():
    for args in (
        ("BUY", None, BTC, 10),
        ("BUY", BTC, None, 10),
        ("BUY", BTC, BTC * 0.995, 0),
    ):
        verdict = check_entry(*args)
        assert verdict["passed"] is False


def test_the_ceiling_the_module_returns_is_one_the_veto_accepts():
    """The invariant that was broken until 2026-10-12.

    `safe_leverage_for_stop` is DERIVED FROM the same inequality
    `check_entry` vetoes with, so the value it returns must pass that
    veto. It did not: the analytic ceiling is the exact supremum of a
    STRICT inequality, and the veto -- which compared prices rather than
    fractions -- refused it at the boundary by roughly 26 ULP. The
    sandbox clamp papered over that with a one-ULP nextafter() which
    could not cross the gap, so for a while the system's "safe" leverage
    was one its own guard rejects.

    Both now evaluate `liquidation_slack`, so they cannot disagree. This
    sweeps geometries in the shape the real callers build -- the stop
    fraction DERIVED from entry/stop, exactly as
    `decision/execution/sandbox_leverage.py` and `decision/trade_candidate.py`
    do -- and asserts the ceiling is accepted every time.
    """
    from decision.risk.liquidation import (
        check_entry,
        safe_leverage_for_stop,
    )

    disagreements = []
    for i in range(1, 400):
        entry = 1.0 + i * 0.01
        stop = entry * (1 - i / 2000.0)
        stop_fraction = abs(entry - stop) / entry
        ceiling = safe_leverage_for_stop(stop_fraction)
        if ceiling is None:
            continue
        if not check_entry("BUY", entry, stop, ceiling)["passed"]:
            disagreements.append((stop_fraction, ceiling))
    assert not disagreements, disagreements


def test_liquidation_slack_pins_the_sign_of_the_shared_predicate():
    """`liquidation_slack` is the ONE predicate; pin its sign directly."""
    from decision.risk.liquidation import (
        liquidation_slack,
        safe_leverage_for_stop,
    )

    stop_fraction = 0.00604
    ceiling = safe_leverage_for_stop(stop_fraction)

    # At its own ceiling the geometry must be ACCEPTED.
    assert liquidation_slack(ceiling, stop_fraction) > 0
    # A hair more leverage must be refused -- the sign is what the veto
    # reads, so this is the boundary, not a cosmetic check.
    assert liquidation_slack(ceiling * 1.01, stop_fraction) <= 0
    # Below 1x, and unparseable input, are None rather than a number.
    assert liquidation_slack(0, stop_fraction) is None
    assert liquidation_slack("bad", stop_fraction) is None
