"""The pre-registered FVG stop-width filter (AEGIS_FVG_MIN_STOP).

Pre-registered 2026-10-04 BEFORE any walk-forward run:
    cutoff  0.30% of price
    gate    PF >= 1.2 on n >= 100, >= 2 of 4 folds clearing standalone
    on fail FVG retires

Two properties are pinned here, and the second is the one that
matters:

1. UNSET means today's behaviour exactly. A pre-registration that
   silently changes the default is not a pre-registration.

2. A candidate narrower than the cutoff is REFUSED OUTRIGHT -- the
   strategy proposes no geometry at all. It is not "widened", and it is
   not allowed to fall through to the engine's mode defaults. A
   fallback would quietly turn "this FVG was too narrow to trade" into
   "a different, unmeasured trade happened instead", which is how a
   filter ends up reporting on something other than what it claims.
"""

import os

import pytest

from strategy.fvg import FVGStrategy


def _strategy():
    return FVGStrategy()


def _analysis(price, atr, fvg_lower=99.99, fvg_upper=100.0):
    """A minimal analysis dict shaped the way _structural_levels reads it.

    The gap sits just UNDER price by default (lower 99.99 at price
    100) because stop WIDTH is measured price-to-stop, not as the ATR
    buffer alone::

        sl       = lower - atr * 0.25
        width    = (price - sl) / price

    With lower 99.99 the ATR buffer is the dominant term, so the
    fixtures below can dial an exact stop width.
    """
    return {
        "price": price,
        "indicators": {"atr14": atr},
        "structure": {"liquidity": {}},
        "fvg": {"lower": fvg_lower, "upper": fvg_upper},
    }


def _width_for(price, atr, lower):
    """The stop width the strategy will produce, for fixture checking."""
    return (price - (lower - atr * 0.25)) / price


class TestUnsetIsUnchanged:
    def test_no_env_returns_geometry(self, monkeypatch):
        monkeypatch.delenv("AEGIS_FVG_MIN_STOP", raising=False)
        sl, tp = _strategy()._structural_levels(
            _analysis(price=100.0, atr=0.04), "BUY",
            {"lower": 99.99, "upper": 100.0},
        )
        assert sl is not None and tp is not None

    def test_blank_and_junk_env_are_ignored(self, monkeypatch):
        for junk in ("", "  ", "abc"):
            monkeypatch.setenv("AEGIS_FVG_MIN_STOP", junk)
            sl, _tp = _strategy()._structural_levels(
                _analysis(price=100.0, atr=0.04), "BUY",
                {"lower": 99.99, "upper": 100.0},
            )
            assert sl is not None, junk


class TestFilterRefusesNarrowGeometry:
    def test_narrow_stop_is_refused(self, monkeypatch):
        monkeypatch.setenv("AEGIS_FVG_MIN_STOP", "0.0030")
        # lower 99.99, buffer 0.01 -> stop 99.98 -> width 0.02% of price.
        assert _width_for(100.0, 0.04, 99.99) < 0.0030
        sl, tp = _strategy()._structural_levels(
            _analysis(price=100.0, atr=0.04), "BUY",
            {"lower": 99.99, "upper": 100.0},
        )
        assert sl is None, "a 0.02% stop was allowed through a 0.30% cutoff"
        assert tp is None, (
            "the filter must refuse the PAIR; a target without a stop is "
            "not a refusal"
        )

    def test_wide_stop_survives(self, monkeypatch):
        monkeypatch.setenv("AEGIS_FVG_MIN_STOP", "0.0030")
        # buffer 0.20 -> stop 99.79 -> width 0.21%... still narrow.
        # Use a big buffer: 0.60 -> stop 99.39 -> width 0.61%.
        assert _width_for(100.0, 2.40, 99.99) > 0.0030
        sl, tp = _strategy()._structural_levels(
            _analysis(price=100.0, atr=2.40), "BUY",
            {"lower": 99.99, "upper": 100.0},
        )
        assert sl is not None and tp is not None

    def test_the_comparison_is_against_real_width(self, monkeypatch):
        """Boundary: 0.30% cutoff must let 0.30% through, drop 0.29%."""
        monkeypatch.setenv("AEGIS_FVG_MIN_STOP", "0.0030")
        # width = (100 - (99.99 - atr*0.25)) / 100
        #            = (0.01 + atr*0.25) / 100
        # want width == 0.0030 -> atr*0.25 = 0.29 -> atr = 1.16
        assert _width_for(100.0, 1.16, 99.99) == pytest.approx(0.0030, abs=1e-9)
        at_cutoff, _ = _strategy()._structural_levels(
            _analysis(price=100.0, atr=1.16), "BUY",
            {"lower": 99.99, "upper": 100.0},
        )
        assert at_cutoff is not None, "exactly-at-cutoff was refused"
        # want width == 0.0029 -> atr*0.25 = 0.28 -> atr = 1.12
        assert _width_for(100.0, 1.12, 99.99) == pytest.approx(0.0029, abs=1e-9)
        below, _ = _strategy()._structural_levels(
            _analysis(price=100.0, atr=1.12), "BUY",
            {"lower": 99.99, "upper": 100.0},
        )
        assert below is None, "a 0.29% stop passed a 0.30% cutoff"

    def test_short_side_is_filtered_too(self, monkeypatch):
        monkeypatch.setenv("AEGIS_FVG_MIN_STOP", "0.0030")
        sl, tp = _strategy()._structural_levels(
            _analysis(price=100.0, atr=0.04), "SELL",
            {"lower": 99.99, "upper": 100.0},
        )
        assert sl is None and tp is None

    def test_missing_price_cannot_be_filtered_so_geometry_still_forms(
        self, monkeypatch
    ):
        """No price means no width to compare; refusing here would
        silently disable the strategy instead of filtering it."""
        monkeypatch.setenv("AEGIS_FVG_MIN_STOP", "0.0030")
        analysis = _analysis(price=None, atr=0.04)
        sl, _tp = _strategy()._structural_levels(
            analysis, "BUY", {"lower": 99.99, "upper": 100.0}
        )
        assert sl is not None


class TestStopsAtThePreRegisteredValue:
    """The shipped default is unset. If this ever fails, the filter was
    enabled before it cleared its gate -- which is the exact failure
    pre-registration exists to prevent."""

    def test_default_env_is_not_set(self):
        assert "AEGIS_FVG_MIN_STOP" not in os.environ or not os.environ.get(
            "AEGIS_FVG_MIN_STOP"
        )
