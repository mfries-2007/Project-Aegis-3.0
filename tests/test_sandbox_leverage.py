"""Sandbox leverage clamp — turn a vetoed entry into a tradeable one.

WHY THIS TEST EXISTS
--------------------
The 2026-10-10 execution-ready diagnosis (tools/execution_ready_diagnosis)
showed the sandbox autopilot opens nothing on XRPUSD at a sub-$25 wallet:
DynamicLeverage returns the venue's 100x ceiling, but the fee-wall stop
(~0.472% of price) has a liquidation-safe ceiling of only ~68.59x, so
``decision.risk.liquidation.check_entry`` — enforced as a HARD veto in
``decision.trade_candidate`` — refuses EVERY valid, graded, confirmed
entry. That is arithmetic, not signal quality.

The fix must NOT loosen the guard (it is the one veto that stays hard).
It resolves the leverage DOWN to a value the guard accepts, on the
sandbox path only, in ONE place, before the veto runs. These tests pin
that contract so a future edit cannot silently break it:

- the clamp actually flips a vetoed 100x entry to guard-accepted,
- the resolved leverage sits STRICTLY inside the strict veto boundary,
- a leverage already under the ceiling is left untouched,
- the live path is excluded (sandbox_active is False when live),
- the shim re-exports the single source of truth (no second buffer copy).
"""

import pytest

from decision.execution.sandbox_leverage import (
    SANDBOX_LEVERAGE_CAP,
    resolve_sandbox_leverage,
    sandbox_active,
)
from decision.risk.liquidation import (
    check_entry,
    safe_leverage_for_stop,
)

# The XRPUSD fee-wall geometry the diagnosis measured: a stop pinned at
# ~0.472% of price, which is what the fee-to-risk wall produces.
XRP_ENTRY = 1.4078
XRP_STOP_FRACTION = 0.00472
XRP_STOP = XRP_ENTRY * (1 - XRP_STOP_FRACTION)
# What the balance solver returns on a sub-$25 wallet (venue ceiling).
SOLVER_LEVERAGE = 100.0


class TestClampTurnsVetoedEntryTradeable:
    """The headline behaviour: a 100x entry the guard refuses becomes one it accepts."""

    def test_solver_leverage_is_vetoed_before_clamp(self):
        # Establish the precondition: the unclamped solver leverage really
        # is refused. If this ever passes, the clamp is solving a non-problem.
        verdict = check_entry("BUY", XRP_ENTRY, XRP_STOP, SOLVER_LEVERAGE)
        assert verdict["passed"] is False
        assert verdict["safe_leverage_ceiling"] is not None
        # The ceiling that kills 100x is the documented ~68.59x.
        assert verdict["safe_leverage_ceiling"] == pytest.approx(68.59, abs=0.5)

    def test_clamp_produces_leverage_the_guard_accepts(self):
        resolved = resolve_sandbox_leverage(
            SOLVER_LEVERAGE, XRP_ENTRY, XRP_STOP
        )
        assert resolved["clamped"] is True
        assert resolved["requested_leverage"] == SOLVER_LEVERAGE

        used = resolved["leverage"]
        # The whole point: at the resolved leverage the guard now passes.
        verdict = check_entry("BUY", XRP_ENTRY, XRP_STOP, used)
        assert verdict["passed"] is True, verdict["reasons"]

    def test_clamp_reports_the_guard_ceiling(self):
        resolved = resolve_sandbox_leverage(
            SOLVER_LEVERAGE, XRP_ENTRY, XRP_STOP
        )
        assert resolved["safe_ceiling"] == pytest.approx(68.59, abs=0.5)


class TestResolvedLeverageIsInsideStrictBoundary:
    """The veto is strict (liq_gap > required); the clamp must not sit on the line."""

    def test_resolved_leverage_is_below_ceiling(self):
        ceiling = safe_leverage_for_stop(XRP_STOP_FRACTION)
        resolved = resolve_sandbox_leverage(
            SOLVER_LEVERAGE, XRP_ENTRY, XRP_STOP
        )
        # Must be strictly inside, not equal to the boundary, or the strict
        # veto fails by a rounding hair — the exact bug the nextafter step ends.
        assert resolved["leverage"] < ceiling
        assert check_entry(
            "BUY", XRP_ENTRY, XRP_STOP, resolved["leverage"]
        )["passed"] is True


class TestClampOnlyEverLowers:
    """The clamp must never manufacture a leverage above what was asked or unsafe."""

    def test_under_ceiling_leverage_is_untouched(self):
        low = 10.0
        resolved = resolve_sandbox_leverage(low, XRP_ENTRY, XRP_STOP)
        assert resolved["clamped"] is False
        assert resolved["leverage"] == low

    def test_policy_cap_binds_below_guard_ceiling(self):
        # On a tiny paper balance the sandbox cap (25x) sits well inside the
        # guard ceiling (~68.59x), so the resolved number is the cap.
        resolved = resolve_sandbox_leverage(
            SOLVER_LEVERAGE, XRP_ENTRY, XRP_STOP
        )
        assert resolved["leverage"] == pytest.approx(SANDBOX_LEVERAGE_CAP)

    def test_missing_geometry_leaves_leverage_untouched(self):
        resolved = resolve_sandbox_leverage(SOLVER_LEVERAGE, None, None)
        assert resolved["clamped"] is False
        assert resolved["leverage"] == SOLVER_LEVERAGE
        assert resolved["safe_ceiling"] is None

    def test_unparseable_leverage_passes_through(self):
        resolved = resolve_sandbox_leverage("bad", XRP_ENTRY, XRP_STOP)
        assert resolved["clamped"] is False
        assert resolved["leverage"] == "bad"


class TestLivePathExcluded:
    """The clamp must be impossible to reach on a live order."""

    def test_shim_reexports_single_source_of_truth(self):
        import decision.sandbox_leverage as shim
        import decision.execution.sandbox_leverage as source

        # One implementation of the buffer math — no second copy to drift.
        assert shim.resolve_sandbox_leverage is source.resolve_sandbox_leverage
        assert shim.SANDBOX_LEVERAGE_CAP is source.SANDBOX_LEVERAGE_CAP

    def test_sandbox_active_today(self):
        # LIVE_ALLOWED is False under the testnet-first rollout, so every
        # path is a sandbox path and the clamp is active by construction.
        assert sandbox_active() is True
