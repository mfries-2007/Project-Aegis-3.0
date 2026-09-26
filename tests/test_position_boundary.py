"""Boundary: the live pipeline normalizes the positions list to dict-or-None.

Regression for the deepest zero-trades root cause (2026-09-26): the GUI
path passed the positions LIST into analyze(position=...) while the
decision engines' contract is dict-or-None. An empty list is
falsy-but-not-None, so action_engine's `if position is not None` branch
locked the live action verdict into EXIT/HOLD/MONITOR — no entry verdict
was reachable in the live path. Backtests passed None when flat, which
is why only backtests traded.
"""
import pytest

from decision.execution.action_engine import ActionEngine


@pytest.fixture(scope="module")
def action():
    return ActionEngine()


def _strategy():
    return {"valid": True}


def _probability():
    return {"bull": 62, "bear": 25}


def test_flat_none_yields_entry(action):
    verdict = action.calculate(_strategy(), 82, _probability(), 20, None)
    assert verdict in ("BUY", "SELL")


def test_empty_list_must_not_read_as_a_position(action):
    """The live-path shape: [] used to take the position branch (HOLD)."""
    verdict = action.calculate(_strategy(), 82, _probability(), 20, [])
    assert verdict in ("BUY", "SELL")


def test_real_position_still_takes_hold_branch(action):
    verdict = action.calculate(
        _strategy(), 82, _probability(), 20, {"side": "BUY"}
    )
    assert verdict in ("HOLD", "MONITOR", "EXIT")
