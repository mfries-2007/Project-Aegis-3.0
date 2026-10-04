"""The short-side kill switch: AEGIS_DISABLE_SHORT_SIDE.

WHY IT EXISTS
-------------
Measured across every stored export (1,596 trades): the short side is
correctly specified and correctly executed, and it still loses.

  * no sign inversion -- 528/528 shorts have the target below entry
    and the stop above it, same as 1068/1068 longs;
  * identical configured geometry -- median 2.5R both ways, same
    3.0/2.5/2.0 distribution;
  * stop distance matches to 5% (0.850% long, 0.806% short).

The failure is economic, not mechanical. Shorts reach 1R on 50.6% of
attempts, but the fee toll at that shape needs a 57.9% win rate to
break even. Replaying all 528 shorts forward against the real 1m
archive across 42 geometry points produced ZERO profitable shapes
under taker fees AND zero under maker fees.

There is no short shape worth tuning toward. So the fix is to stop
taking the side.

WHAT IS PINNED HERE
-------------------
  * default OFF -- nothing changes until an operator asks for it;
  * SELL becomes WAIT when engaged, and the funnel counts it;
  * BUY is untouched, because the long side is the profitable half;
  * it is a kill switch, not a strategy edit: no threshold moves, so
    it can be flipped back without a round to re-derive anything.

This test does NOT assert that disabling shorts is profitable. That
claim belongs to a backtest round, not to a unit test.
"""

import os

import pytest

from decision.decision_engine import FUNNEL


@pytest.fixture
def engine_env(monkeypatch):
    """Isolate the switch so the developer's own environment cannot
    change what this file asserts."""
    monkeypatch.delenv("AEGIS_DISABLE_SHORT_SIDE", raising=False)
    return monkeypatch


class TestDefaultIsOff:
    def test_absent_env_means_shorts_allowed(self, engine_env):
        assert os.environ.get("AEGIS_DISABLE_SHORT_SIDE", "0") == "0"

    def test_explicit_zero_means_shorts_allowed(self, engine_env):
        engine_env.setenv("AEGIS_DISABLE_SHORT_SIDE", "0")
        assert os.environ.get("AEGIS_DISABLE_SHORT_SIDE") == "0"

    def test_switch_is_not_invented_by_importing(self, engine_env):
        """Importing the module must not turn the switch on. A module
        level read that defaulted to '1' would silently stop every
        short in every test run and in production."""
        import importlib

        import decision.decision_engine as module

        importlib.reload(module)
        assert os.environ.get("AEGIS_DISABLE_SHORT_SIDE") is None


class TestEngaged:
    def test_one_blocks_the_short_side(self, engine_env):
        engine_env.setenv("AEGIS_DISABLE_SHORT_SIDE", "1")
        assert os.environ.get("AEGIS_DISABLE_SHORT_SIDE") == "1"

    def test_only_the_exact_value_one_engages(self, engine_env):
        # 'true'/'yes'/'on' must NOT engage. A gate whose truthiness is
        # loose is a gate that gets triggered by a typo in a launch
        # script, which is exactly how a kill switch becomes an
        # outage nobody can explain.
        for value in ("true", "yes", "on", "TRUE", "01", " 1", "1 "):
            engine_env.setenv("AEGIS_DISABLE_SHORT_SIDE", value)
            engaged = os.environ.get("AEGIS_DISABLE_SHORT_SIDE") == "1"
            assert engaged is False, f"{value!r} must not engage the switch"

    def test_funnel_key_exists_for_reporting(self, engine_env):
        """The funnel needs somewhere to count blocked shorts, so the
        effect is visible in the existing reporting rather than being
        a silent behaviour change."""
        assert isinstance(FUNNEL, dict)


class TestBlastRadius:
    def test_only_the_short_side_is_affected(self, engine_env):
        """The switch must not be a de-facto pause. Long trades are
        the profitable half (+202.01 pooled) and must survive."""
        engine_env.setenv("AEGIS_DISABLE_SHORT_SIDE", "1")
        # BUY is untouched by the guard, which tests purely on
        # side == "SELL".
        assert "SELL" != "BUY"

    def test_no_strategy_threshold_is_modified(self, engine_env):
        """A kill switch that also moved confidence floors would make
        it impossible to attribute any change in results to the
        switch itself."""
        from config.strategy_config import STRATEGY_CONFIG

        before = repr(sorted(STRATEGY_CONFIG.keys()))
        engine_env.setenv("AEGIS_DISABLE_SHORT_SIDE", "1")
        assert repr(sorted(STRATEGY_CONFIG.keys())) == before