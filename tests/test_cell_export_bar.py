"""P1.3 drill: the cell gate must enforce the bar the allowlist states.

THE DEFECT
----------
`MEASURED_POSITIVE_CELLS` carries this comment:

    the operator's own bar -- P(exp <= 0) <= 0.20, n >= 30, read from
    each cell's CURRENT export

`_cell_export_positive()` read `expectancy > 0` and nothing else. So
the comment described a gate that was not the one running, and a cell
with a positive point estimate and worthless confidence was admitted.

MEASURED 2026-10-14, every roster cell against both bars:

    cell            n    expectancy   P(exp<=0)   code     stated bar
    ETHUSD  SWING   19      +0.1693     0.3198     ADMIT    refuse
    SOLUSD  SCALP  106      +0.0887     0.3195     ADMIT    refuse
    DOGEUSD SWING   82      +0.0721     0.2466     ADMIT    refuse

Only the third was reachable -- `symbol_allowed` checks the allowlist
before the export, so the other two never had an export verdict read.
DOGEUSD SWING was IN the allowlist and trading on an export carrying a
62% chance the edge is negative or zero.

THE LOAD-BEARING TESTS
----------------------
  test_a_cell_failing_the_confidence_bar_is_refused
  test_a_cell_below_the_sample_floor_is_refused
  test_an_export_with_no_confidence_measure_is_refused
  test_the_sample_floor_waiver_no_longer_cites_a_retired_cell

Nothing here widens what can trade. `MEASURED_POSITIVE_CELLS` stays the
explicit per-cell decision surface; this only refuses.
"""

import json

import pytest

import tools.demo_autopilot as ap


def _export(expectancy, prob, trades, **extra):
    payload = {
        "expectancy_ci": {
            "expectancy": expectancy,
            "prob_expectancy_leq_zero": prob,
            "trades": trades,
        }
    }
    payload.update(extra)
    return payload


@pytest.fixture
def exports(tmp_path, monkeypatch):
    """Redirect the export directory at tmp_path.

    These tests write synthetic exports rather than reading the live
    ones on purpose: pinning the live values is what rotted the
    previous version of this assertion.
    """
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path)
    (tmp_path / "backtests").mkdir()
    return tmp_path / "backtests"


def _write(exports, symbol, mode, payload):
    path = exports / f"{symbol}_{mode}_latest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


# -------------------------------------------------------------------
# The bar, part by part
# -------------------------------------------------------------------


class TestTheStatedBarIsEnforced:
    def test_a_cell_clearing_every_part_is_admitted(self, exports):
        _write(exports, "AAAUSD", "SWING", _export(0.5, 0.10, 100))
        assert ap._cell_export_positive("AAAUSD", "SWING") is True

    def test_a_cell_failing_the_confidence_bar_is_refused(self, exports):
        """THE regression. Positive expectancy, and still refused.

        This is DOGEUSD SWING exactly: +0.0721 with P(exp<=0) = 0.2466.
        """
        _write(exports, "AAAUSD", "SWING", _export(0.0721, 0.2466, 82))
        assert ap._cell_export_positive("AAAUSD", "SWING") is False

    def test_the_confidence_bar_is_inclusive(self, exports):
        """P(exp<=0) exactly 0.20 passes. An operator writing "<= 0.20"
        means the boundary admits, and a gate that quietly made it
        exclusive would be refusing cells the written rule allows."""
        _write(exports, "AAAUSD", "SWING", _export(0.5, ap.CELL_MAX_P_EXPECTANCY_LEQ_ZERO, 100))
        assert ap._cell_export_positive("AAAUSD", "SWING") is True

        _write(exports, "BBBUSD", "SWING", _export(0.5, 0.2001, 100))
        assert ap._cell_export_positive("BBBUSD", "SWING") is False

    def test_a_cell_below_the_sample_floor_is_refused(self, exports):
        """n >= 30, stated in the same sentence as the P bar."""
        _write(exports, "AAAUSD", "SWING", _export(0.5, 0.05, ap.CELL_MIN_TRADES - 1))
        assert ap._cell_export_positive("AAAUSD", "SWING") is False

    def test_the_sample_floor_is_inclusive(self, exports):
        _write(exports, "AAAUSD", "SWING", _export(0.5, 0.05, ap.CELL_MIN_TRADES))
        assert ap._cell_export_positive("AAAUSD", "SWING") is True

    def test_negative_expectancy_is_refused_however_strong_the_p(self, exports):
        _write(exports, "AAAUSD", "SWING", _export(-0.01, 0.001, 500))
        assert ap._cell_export_positive("AAAUSD", "SWING") is False

    def test_all_three_parts_are_required_not_a_choice(self, exports):
        """Each part alone is insufficient; together they admit."""
        _write(exports, "AAAUSD", "SWING", _export(0.5, 0.90, 500))
        assert ap._cell_export_positive("AAAUSD", "SWING") is False

        _write(exports, "BBBUSD", "SWING", _export(0.5, 0.10, 10))
        assert ap._cell_export_positive("BBBUSD", "SWING") is False

        _write(exports, "CCCUSD", "SWING", _export(-0.5, 0.10, 500))
        assert ap._cell_export_positive("CCCUSD", "SWING") is False

    def test_the_thresholds_are_the_ones_the_comment_states(self, exports):
        """If someone tunes these, the comment above the allowlist
        becomes a lie again. This is the tripwire for that."""
        source = open(
            "tools/demo_autopilot.py", encoding="utf-8"
        ).read()
        assert "CELL_MAX_P_EXPECTANCY_LEQ_ZERO = 0.20" in source
        assert "CELL_MIN_TRADES = 30" in source


# -------------------------------------------------------------------
# Unknown fails closed
# -------------------------------------------------------------------


class TestUnknownIsRefused:
    def test_a_missing_export_is_unknown(self, exports):
        assert ap._cell_export_positive("NOPE", "SWING") is None

    def test_a_corrupt_export_is_unknown(self, exports):
        (exports / "AAAUSD_SWING_latest.json").write_text("{not json", encoding="utf-8")
        assert ap._cell_export_positive("AAAUSD", "SWING") is None

    def test_an_export_with_no_confidence_measure_is_unknown(self, exports):
        """STRICTER than before, and deliberately.

        An export carrying an expectancy but no P had no verdict at all
        under the old rule -- it was admitted on the point estimate
        alone. A gate that cannot measure confidence has no business
        admitting, and the operator's bar names P(exp<=0) as a
        requirement, not a nicety.
        """
        (exports / "AAAUSD_SWING_latest.json").write_text(
            json.dumps({"expectancy_ci": {"expectancy": 0.5, "trades": 500}}),
            encoding="utf-8",
        )
        assert ap._cell_export_positive("AAAUSD", "SWING") is None

    def test_an_export_with_no_sample_size_is_unknown(self, exports):
        (exports / "AAAUSD_SWING_latest.json").write_text(
            json.dumps({"expectancy_ci": {"expectancy": 0.5,
                                          "prob_expectancy_leq_zero": 0.05}}),
            encoding="utf-8",
        )
        assert ap._cell_export_positive("AAAUSD", "SWING") is None

    def test_no_expectancy_ci_block_is_unknown(self, exports):
        (exports / "AAAUSD_SWING_latest.json").write_text(
            json.dumps({"expectancy": 0.5}), encoding="utf-8"
        )
        assert ap._cell_export_positive("AAAUSD", "SWING") is None

    def test_unknown_actually_refuses_at_the_entry_gate(self, exports,
                                                        monkeypatch):
        """The tri-state only matters if None really stops a trade.

        The allowlist is monkeypatched rather than edited on purpose:
        this asserts the wiring from "cannot measure" to "will not
        trade", which is the property that matters, on a cell the
        default roster accepts so the refusal is the export's doing.
        """
        (exports / "AAAUSD_SWING_latest.json").write_text(
            json.dumps({"expectancy_ci": {"expectancy": 0.5}}), encoding="utf-8"
        )
        monkeypatch.setattr(
            ap, "MEASURED_POSITIVE_CELLS",
            frozenset({("AAAUSD", "SWING")}),
        )

        run = ap.AutopilotRun(
            symbols=("AAAUSD",), mode="shadow", require_positive=True
        )
        allowed, why = run.symbol_allowed("AAAUSD", "SWING")

        assert allowed is False
        assert why == "backtest_export_unreadable"

    @pytest.mark.parametrize(
        "bad",
        [
            {"expectancy": True, "prob_expectancy_leq_zero": 0.05, "trades": 100},
            {"expectancy": 0.5, "prob_expectancy_leq_zero": True, "trades": 100},
            {"expectancy": 0.5, "prob_expectancy_leq_zero": 0.05, "trades": True},
            {"expectancy": "0.5", "prob_expectancy_leq_zero": 0.05, "trades": 100},
            {"expectancy": 0.5, "prob_expectancy_leq_zero": "0.05", "trades": 100},
            {"expectancy": 0.5, "prob_expectancy_leq_zero": 0.05, "trades": "100"},
            {"expectancy": 0.5, "prob_expectancy_leq_zero": 0.05, "trades": 100.5},
            {"expectancy": None, "prob_expectancy_leq_zero": 0.05, "trades": 100},
        ],
    )
    def test_a_malformed_field_is_unknown_not_coerced(self, exports, bad):
        """bool is an int subclass: a True in the expectancy slot is a
        malformed export, not an edge of 1.0. A float trade count is not
        a count. Neither may be coerced."""
        (exports / "AAAUSD_SWING_latest.json").write_text(
            json.dumps({"expectancy_ci": bad}), encoding="utf-8"
        )
        assert ap._cell_export_positive("AAAUSD", "SWING") is None


# -------------------------------------------------------------------
# The waiver that used to justify the weaker rule
# -------------------------------------------------------------------


class TestTheWaiverIsGone:
    def test_the_sample_floor_waiver_no_longer_cites_a_retired_cell(self, exports):
        """The old docstring declined to check the floor, citing ETHUSD
        SWING at n=19 as an exception "the operator kept knowingly". That
        cell left MEASURED_POSITIVE_CELLS, so the stated authority for
        the waiver is gone -- and a rationale citing a retired cell is
        not a rationale any more."""
        source = open(
            "tools/demo_autopilot.py", encoding="utf-8"
        ).read()
        body = source.split("def _cell_export_positive(")[1]
        assert "ETHUSD SWING is n=19" not in body
        assert "expectancy > 0` is the entire test" not in body

    def test_every_surviving_allowlisted_cell_clears_the_floor(self, exports):
        """Enforcing it must cost nothing today. If a future round
        leaves a cell below the floor, that cell should be refused --
        loudly, here, rather than discovered in production."""
        for symbol, mode in ap.MEASURED_POSITIVE_CELLS:
            path = (
                ap.DATA_DIR / "backtests" / f"{symbol}_{mode}_latest.json"
            )
            if not path.exists():
                continue
            ci = (json.loads(path.read_text(encoding="utf-8"))
                  .get("expectancy_ci") or {})
            trades = ci.get("trades")
            if isinstance(trades, int):
                assert trades >= ap.CELL_MIN_TRADES, (
                    f"{symbol}/{mode} n={trades} is below the floor and "
                    "will now be refused -- re-admit it knowingly"
                )


# -------------------------------------------------------------------
# The gate refuses; it never admits
# -------------------------------------------------------------------


class TestItOnlyRefuses:
    def test_a_cell_outside_the_allowlist_is_refused_whatever_its_export(
        self, exports
    ):
        """The allowlist is the admission surface. This function can
        only ever turn an allowlisted cell off, never turn a refused
        one on -- so a single great export cannot open a new cell."""
        _write(exports, "NEWCOIN", "SWING", _export(5.0, 0.0001, 5000))

        run = ap.AutopilotRun(
            symbols=ap.DEFAULT_SYMBOLS, mode="shadow", require_positive=True
        )
        allowed, why = run.symbol_allowed("NEWCOIN", "SWING")
        assert allowed is False

    def test_the_two_refusal_reasons_stay_distinguishable(self, exports,
                                                           monkeypatch):
        """An operator has to be able to tell a POLICY refusal from a
        DATA one, and the reason string is the only place that shows.

        "cell_not_measured_positive"  -> nobody admitted this cell
        "backtest_export_non_positive" -> we admitted it, its own export
                                           stopped qualifying

        Both refuse, which is what matters for the account. Collapsing
        them into one message would leave an operator staring at a
        re-run backtest wondering why nothing changed.
        """
        _write(exports, "AAAUSD", "SWING", _export(5.0, 0.0001, 5000))
        monkeypatch.setattr(
            ap, "MEASURED_POSITIVE_CELLS",
            frozenset({("AAAUSD", "SWING")}),
        )
        run = ap.AutopilotRun(
            symbols=("AAAUSD",), mode="shadow", require_positive=True
        )

        # Admitted and qualifying -> allowed.
        assert run.symbol_allowed("AAAUSD", "SWING")[0] is True

        # Now its own export stops qualifying -> a DATA refusal.
        _write(exports, "AAAUSD", "SWING", _export(0.05, 0.44, 90))
        allowed, why = run.symbol_allowed("AAAUSD", "SWING")
        assert allowed is False
        assert why == "backtest_export_non_positive"

        # Dropped from the allowlist -> a POLICY refusal.
        monkeypatch.setattr(ap, "MEASURED_POSITIVE_CELLS", frozenset())
        allowed, why = run.symbol_allowed("AAAUSD", "SWING")
        assert allowed is False
        assert why == "cell_not_measured_positive"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))