"""The entry-side liquidation guard, tested against the XRP geometries.

THE TWO BUGS THIS FILE PINS
---------------------------
1. **The guard never ran.** `decision/trade_candidate.py` read
   `candidate.get("leverage")` — a name that does not exist in that
   function. The `NameError` was swallowed by the surrounding
   ``except Exception``, so `liquidation_check` was None on every
   candidate AEGIS ever built and the "HARD veto" vetoed nothing. The
   first test below fails against that code.

2. **Two copies of the safety buffer.** The trailing stop carried its
   own `LIQUIDATION_BUFFER = 1.5` and the entry veto used
   `liquidation.SAFETY_BUFFER = 1.5`. Equal by luck, not by
   construction. The entry veto now imports the same object the
   trailing guard resolves from.

THE XRP GEOMETRY UNDER TEST
---------------------------
XRPUSD is the only instrument a $2-$4 account can open at all
(lot 1.0, tick 0.0001, max 100x), so it is the instrument the guard has
to be honest about. Its scalp stop cannot sit tighter than the fee wall
(`decision.risk.fee_wall.min_stop_fraction`, 0.472% of price), and
`DynamicLeverage` puts a sub-$25 balance at the venue's 100x ceiling.
At 100x the liquidation price is `1/100 - MMR` ≈ 0.25% away — LESS than
the stop the fee wall forces. The exchange closes the position before
the stop can act, which is not a worse trade, it is a broken risk model.

So the arithmetic result these tests assert is uncomfortable and
deliberate: **at the fee-wall stop, 100x is refused and the ceiling is
about 68x.** Refusing is the whole point of the guard.
"""

from __future__ import annotations

import pytest

from decision.risk.adaptive_trailing import LIQUIDATION_BUFFER
from decision.risk.fee_wall import min_stop_fraction
from decision.risk.liquidation import (
    SAFETY_BUFFER,
    liquidation_price,
    safe_leverage_for_stop,
)
from decision.trade_candidate import TradeCandidateEngine

XRP = "XRPUSD"

# The price the XRP analysis context (data/xrp_analysis_context.json) was
# written at, and the venue's per-symbol ceiling (config.instruments).
PRICE = 1.4941
SPEC_MAX_LEVERAGE = 100.0

# The scalp stop the fee wall forces on XRP: 2.2 x 5m ATR clamped UP to
# the wall floor. This is the NARROWEST stop XRP can fire, so it is the
# most favourable case the guard will ever see — anything the guard
# refuses at this stop is refused at every wider stop too.
def _stop_fraction():
    return float(min_stop_fraction(XRP))


def _projection(leverage=None, **overrides):
    projection = {
        "valid": True,
        "affordable": True,
        "required_leverage": SPEC_MAX_LEVERAGE,
        "maximum_leverage": SPEC_MAX_LEVERAGE,
        "margin_required": 1.0,
        "available_margin": 100.0,
    }
    if leverage is not None:
        projection["leverage"] = leverage
    projection.update(overrides)
    return projection


def _evaluate(leverage=None, stop_fraction=None, side="BUY", **overrides):
    """One XRP candidate through the real candidate engine."""
    fraction = _stop_fraction() if stop_fraction is None else stop_fraction
    stop = (
        PRICE * (1.0 - fraction)
        if side == "BUY"
        else PRICE * (1.0 + fraction)
    )
    take_profit = (
        PRICE + (PRICE - stop) * 3.0
        if side == "BUY"
        else PRICE - (stop - PRICE) * 3.0
    )
    return TradeCandidateEngine().evaluate(
        strategy={"valid": True, "side": side, "strategy": "XRP Momentum"},
        confluence={"bias": side, "score": 80, "bull_score": 80, "bear_score": 10},
        trade_filter={"approved": True},
        account_projection=_projection(leverage, **overrides),
        entry=PRICE,
        stop_loss=stop,
        take_profit=take_profit,
        confidence=90,
        verdict={"verdict": "EXECUTE"},
    )


@pytest.fixture(autouse=True)
def _unverified_default_mmr(monkeypatch):
    """Pin the maintenance-margin rate so the numbers here are stable."""
    monkeypatch.delenv("AEGIS_MAINTENANCE_MARGIN", raising=False)


@pytest.fixture(autouse=True)
def _guard_in_isolation(monkeypatch):
    """Disable the sandbox leverage resolver for this module.

    2026-10-10: decision/execution/sandbox_leverage.py now RESOLVES an
    untradeable leverage (100x -> the guard-accepted ceiling, capped
    at 25x) BEFORE this veto runs — the intended pipeline on every
    non-live path. These tests pin the GUARD ITSELF (that 100x on the
    XRP geometry is refused, that the ceiling is the module's own
    number), so the resolver is switched off here; the resolve-then-
    veto pipeline it creates is pinned by
    tests/test_leverage_ceiling_clamp.py and by the two pipeline tests
    at the bottom of this file.
    """
    import decision.execution.sandbox_leverage as sandbox

    monkeypatch.setattr(sandbox, "sandbox_active", lambda: False)


# ---------------------------------------------------------------------------
# 1. The guard runs at all — the swallowed-NameError regression
# ---------------------------------------------------------------------------


def test_the_entry_guard_actually_evaluates_on_the_xrp_geometry():
    """Before the repair this was None on every candidate: the guard read
    a name that did not exist, the NameError was swallowed, and the
    'hard veto' never fired anywhere in AEGIS."""
    result = _evaluate()

    assert result["liquidation_check"] is not None
    assert result["liquidation_leverage"] == SPEC_MAX_LEVERAGE
    assert result["liquidation_check"]["liquidation_price"] is not None


# ---------------------------------------------------------------------------
# 2. The XRP geometry at the venue ceiling is refused
# ---------------------------------------------------------------------------


def test_xrp_at_100x_is_refused_because_liquidation_comes_first():
    result = _evaluate()

    assert result["candidate_valid"] is True, "the setup itself is fine"
    assert result["execution_ready"] is False
    assert result["liquidation_veto"] is True
    check = result["liquidation_check"]
    assert check["passed"] is False
    assert check["reasons"], "a refusal must say why"
    assert "buffer" in " ".join(check["reasons"])


def test_the_refusal_quotes_the_shared_buffer():
    check = _evaluate()["liquidation_check"]
    assert str(SAFETY_BUFFER) in " ".join(check["reasons"])


def test_the_refusal_carries_the_ceiling_so_it_is_actionable():
    check = _evaluate()["liquidation_check"]
    ceiling = check["safe_leverage_ceiling"]
    assert ceiling is not None
    assert 60 < ceiling < 75, f"XRP ceiling moved unexpectedly: {ceiling}"


def test_the_conflict_is_arithmetic_not_tuning():
    """Independent of the engine: at 100x, the gap to liquidation is
    smaller than the stop the fee wall forces — times the buffer."""
    fraction = _stop_fraction()
    stop = PRICE * (1.0 - fraction)
    liq = liquidation_price("BUY", PRICE, SPEC_MAX_LEVERAGE)
    liq_gap = abs(PRICE - float(liq))
    required = abs(PRICE - stop) * SAFETY_BUFFER

    assert liq_gap < required


def test_the_short_side_geometry_is_refused_mirrored():
    result = _evaluate(side="SELL")
    assert result["liquidation_veto"] is True
    assert result["execution_ready"] is False


# ---------------------------------------------------------------------------
# 3. The guard vetoes the LEVERAGE, not the trade
# ---------------------------------------------------------------------------


def test_the_same_xrp_geometry_passes_below_the_ceiling():
    """Nothing about the signal changes — only the leverage. This is what
    makes the fix a leverage decision rather than a strategy one."""
    result = _evaluate(leverage=60.0)

    assert result["candidate_valid"] is True
    assert result["liquidation_veto"] is False
    assert result["execution_ready"] is True
    assert result["liquidation_check"]["passed"] is True


def test_the_veto_boundary_is_the_measured_ceiling():
    """The guard's edge has to be the ceiling the module computes — not a
    second, hand-tuned threshold that could drift away from it."""
    ceiling = safe_leverage_for_stop(_stop_fraction())
    assert ceiling is not None
    last_safe = int(ceiling)

    passed = _evaluate(leverage=float(last_safe))
    refused = _evaluate(leverage=float(last_safe + 1))

    assert passed["liquidation_check"]["passed"] is True
    assert refused["liquidation_check"]["passed"] is False


def test_a_wider_stop_is_refused_at_a_leverage_the_wall_stop_survives():
    """Sanity in the other direction: the guard is sensitive to the stop,
    not just to the leverage."""
    fraction = _stop_fraction()
    at_wall = _evaluate(leverage=68.0)
    wider = _evaluate(leverage=68.0, stop_fraction=fraction * 2.0)

    assert at_wall["liquidation_check"]["passed"] is True
    assert wider["liquidation_check"]["passed"] is False


# ---------------------------------------------------------------------------
# 4. Where the leverage comes from
# ---------------------------------------------------------------------------


def test_the_account_projection_supplies_leverage_when_no_argument_is_given():
    result = _evaluate(leverage=SPEC_MAX_LEVERAGE)
    assert result["liquidation_check"]["leverage"] == SPEC_MAX_LEVERAGE


def test_the_explicit_leverage_argument_wins_over_the_projection():
    """The engine passes the number it sized the position with; that one
    governs, because it is the leverage the position will actually open
    at. Without it, the trailing stop and the entry veto would be sizing
    against different leverage for the same trade."""
    result = _evaluate(leverage=60.0)
    assert result["liquidation_leverage"] == 60.0
    assert result["liquidation_check"]["passed"] is True


def test_an_unleveraged_candidate_is_untouched():
    """Every path that states no leverage behaves exactly as before — the
    guard must not be a new source of refusals for unleveraged callers."""
    result = TradeCandidateEngine().evaluate(
        strategy={"valid": True, "side": "BUY", "strategy": "XRP Momentum"},
        confluence={"bias": "BUY", "score": 80, "bull_score": 80, "bear_score": 10},
        trade_filter={"approved": True},
        account_projection={
            "valid": True,
            "affordable": True,
            "maximum_leverage": SPEC_MAX_LEVERAGE,
            "margin_required": 1.0,
            "available_margin": 100.0,
        },
        entry=PRICE,
        stop_loss=PRICE * 0.98,
        take_profit=PRICE * 1.06,
        confidence=90,
        verdict={"verdict": "EXECUTE"},
    )

    assert result["liquidation_check"] is None
    assert result["liquidation_veto"] is False
    assert result["execution_ready"] is True


# ---------------------------------------------------------------------------
# 5. One buffer, owned in one place
# ---------------------------------------------------------------------------


def test_the_entry_veto_and_the_trailing_guard_share_one_object():
    """Identity, not equality: two 1.5 literals are equal until someone
    edits one of them."""
    assert LIQUIDATION_BUFFER is SAFETY_BUFFER


# ---------------------------------------------------------------------------
# 6. The resolve-then-veto pipeline (with the sandbox resolver ON)
# ---------------------------------------------------------------------------

def test_the_sandbox_pipeline_resolves_100x_instead_of_vetoing_it(
    monkeypatch,
):
    """The live behaviour the operator's autopilot actually gets: the
    resolver lowers 100x to a leverage the guard accepts, so the
    candidate is execution_ready instead of starved at the last gate.

    This is the same XRP geometry the isolation tests above refuse at
    100x — nothing about the signal changed, only the leverage the
    position would open at.
    """
    _restore_sandbox(monkeypatch)
    result = _evaluate()  # sandbox resolver ACTIVE

    assert result["liquidation_veto"] is False
    assert result["liquidation_check"]["passed"] is True
    assert result["execution_ready"] is True
    assert result["liquidation_leverage"] < SPEC_MAX_LEVERAGE


def test_the_sandbox_resolver_never_exceeds_its_policy_cap(monkeypatch):
    """25x policy cap (decision/execution/sandbox_leverage.py): a tiny
    paper balance under an unsupervised autopilot does not sit on the
    guard's ~68x survival boundary."""
    _restore_sandbox(monkeypatch)
    from decision.execution.sandbox_leverage import SANDBOX_LEVERAGE_CAP

    result = _evaluate()
    assert result["liquidation_leverage"] <= SANDBOX_LEVERAGE_CAP


def _restore_sandbox(monkeypatch):
    """Pin the resolver ON for the pipeline tests.

    These tests exercise the resolve-then-veto PIPELINE, which only
    exists while the sandbox resolver is active, so the state is pinned
    rather than derived from the live gate. The shipped default
    (`sandbox_active = not LIVE_ALLOWED`) flipped to OFF when the
    operator opened the live gate on 2026-10-18 (Phases.md deviation
    note); deriving the resolver from it would silently turn these
    tests into veto tests, which the isolation section above already
    covers."""
    import decision.execution.sandbox_leverage as sandbox

    monkeypatch.setattr(
        sandbox,
        "sandbox_active",
        lambda: True,
    )


def test_the_trailing_guard_does_not_restate_the_buffer_as_a_literal():
    """A future edit that re-hardcodes 1.5 in the trailing module would
    pass the equality test above and fail this one."""
    import inspect

    import decision.risk.adaptive_trailing as adaptive

    source = inspect.getsource(adaptive)
    assert "LIQUIDATION_BUFFER = 1.5" not in source
    assert "LIQUIDATION_BUFFER = SAFETY_BUFFER" in source
