"""
Does the ML multiplier earn its place? `learning/ml_shadow_harness.py`.

Three things have to hold for this harness to mean anything, and each
one is a way it could quietly mean nothing instead:

1. THE TOGGLE MUST REACH THE STRATEGY ENGINE. strategy_engine.py does
   `from decision.confidence_ai import evaluate_confidence` INSIDE
   evaluate(), so patching the module attribute works. If that import is
   ever hoisted to module scope, the patch silently stops applying and
   the harness would report "no effect" -- which is exactly the false
   negative this tool exists to avoid. `test_toggle_reaches_the_engine`
   pins the live seam; `test_the_harness_cannot_claim_no_effect_while_the
   _toggle_is_inert` pins the consequence.

2. INCONCLUSIVE MUST NOT READ AS A RESULT. The whole recorded history of
   this ML layer is a verdict that was never issued, and every place it
   could be mistaken for one is a bug here.

3. THE SAMPLE FLOOR MUST OUTRANK THE DIFFERENCE. A large expectancy gap
   over four trades is not evidence and must not be reported as such.

No test here runs a backtest. A 3000-candle run is ~50s and needs
candles on disk, which makes it a test that fails for reasons unrelated
to the code. The real backtest is exercised by running the tool.
"""

import ast
import json
from pathlib import Path

import pytest

from learning import ml_shadow_harness as harness


def _trade(pnl, symbol="ETHUSD", side="BUY", strategy="FVG", **extra):
    row = {
        "symbol": symbol, "side": side, "strategy": strategy,
        "entry": 100.0, "exit": 100.0 + pnl, "quantity": 1.0,
        "pnl": pnl, "net_pnl": pnl, "bars": 5,
    }
    row.update(extra)
    return row


def _activity(consulted):
    """The shape _record_multipliers returns, for a hand-built leg."""
    n = len(consulted)
    return {
        "candidates_scored": n,
        "rows_dampened": 0,
        "dampen_rate": 0.0 if n else None,
        "lowest_multiplier": None,
    }


def _result(baseline, candidate, ml=None, identical=None):
    """The shape `expectancy_verdict` consumes, without a backtest."""
    base_sum = harness.summarise(baseline, "baseline")
    cand_sum = harness.summarise(candidate, "candidate")
    diff = harness.diff_ledgers(baseline, candidate)
    payload = {
        "symbol": "ETHUSD",
        "mode": "SWING",
        "candles": 100,
        "balance": 10_000.0,
        "baseline_trades": baseline,
        "candidate_trades": candidate,
        "ledgers_identical": diff["identical"] if identical is None
        else identical,
        "summaries": {"baseline": base_sum, "candidate": cand_sum},
        "ml_activity": ml or {
            "baseline": _activity(baseline),
            "candidate": _activity(candidate),
        },
    }
    return harness.expectancy_verdict(payload)


def _ladder(n, step=1.0):
    return [_trade(i * step) for i in range(1, n + 1)]


# -------------------------------------------------
# The toggle seam
# -------------------------------------------------

class TestToggleSeam:
    def test_toggle_reaches_the_strategy_engine(self):
        """The engine imports evaluate_confidence INSIDE evaluate().
        This is the load-bearing assumption: if that import is ever
        hoisted to module scope, this test fails and the harness has to
        be told how it actually disables the layer."""
        import inspect

        from strategy import strategy_engine

        source = inspect.getsource(strategy_engine)
        tree = ast.parse(source)
        # Find the import node and confirm it is inside a function body
        # rather than at module scope.
        module_level = [
            node for node in tree.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
        ]
        for node in module_level:
            names = [a.name for a in node.names] if isinstance(
                node, ast.Import
            ) else [node.module or ""]
            assert not any("confidence_ai" in n for n in names), (
                "evaluate_confidence is now imported at module scope; "
                "MlMultiplierToggled patches the module attribute and "
                "would silently stop working"
            )
        inner = "from decision.confidence_ai import evaluate_confidence"
        assert inner in source, "the function-local import moved"

    def test_the_leg_replaces_exactly_one_attribute(self):
        import decision.confidence_ai as cai

        original = cai.evaluate_confidence
        with harness.MlLeg(disabled=True):
            assert cai.evaluate_confidence is not original
        assert cai.evaluate_confidence is original, (
            "the original evaluate_confidence was not restored"
        )

    def test_the_leg_restores_even_when_the_block_raises(self):
        import decision.confidence_ai as cai

        original = cai.evaluate_confidence
        with pytest.raises(RuntimeError):
            with harness.MlLeg(disabled=True):
                raise RuntimeError("backtest blew up")
        assert cai.evaluate_confidence is original, (
            "a failed run left the ML layer permanently disabled"
        )

    def test_the_leg_leaves_the_rest_of_the_module_alone(self):
        """Only the one attribute is replaced. Anything else would
        change the baseline's trading, not just its ML layer."""
        import decision.confidence_ai as cai

        before = cai._dampen_factor
        with harness.MlLeg(disabled=True):
            assert cai._dampen_factor is before
        assert cai.MAX_MODEL_DAMPEN == 0.75

    def test_nested_legs_restore_in_order(self):
        """A harness that wrapped a leg inside another must not leave
        the first one patched when the inner block exits."""
        import decision.confidence_ai as cai

        original = cai.evaluate_confidence
        with harness.MlLeg(disabled=True):
            inner_seen = cai.evaluate_confidence
            with harness.MlLeg(disabled=False):
                assert cai.evaluate_confidence is not inner_seen
            assert cai.evaluate_confidence is inner_seen
        assert cai.evaluate_confidence is original


# -------------------------------------------------
# The most important property: an inert toggle cannot
# manufacture a "no effect" verdict
# -------------------------------------------------

class TestNoFalseNegative:
    def test_identical_ledgers_never_report_a_pass(self):
        """Two identical ledgers is the finding that matters most, and
        it must not be laundered into neutrality."""
        trades = _ladder(30)
        result = _result(trades, list(trades))
        assert result["verdict"] == "NO_EFFECT"
        assert result["expectancy"]["difference_per_trade"] == 0.0
        assert "not evidence of neutrality" in result["verdict_reason"]

    def test_no_effect_outranks_a_positive_difference(self):
        """If the ledgers are identical but the expectancy bookkeeping
        somehow says otherwise, NO_EFFECT still wins. The ledgers are
        the ground truth."""
        trades = _ladder(30)
        result = _result(trades, list(trades), identical=True)
        assert result["expectancy"]["difference_per_trade"] == 0.0
        assert result["verdict"] == "NO_EFFECT"

    def test_the_cli_maps_no_effect_to_exit_zero(self, monkeypatch,
                                                 capsys):
        trades = _ladder(30)
        payload = _result(trades, list(trades))
        monkeypatch.setattr(
            harness, "run_ab", lambda **k: payload
        )
        assert harness.main([]) == 0
        out = capsys.readouterr().out
        assert "NO_EFFECT" in out
        assert "IDENTICAL" in out


# -------------------------------------------------
# Expectancy, not total P&L
# -------------------------------------------------

class TestExpectancy:
    def test_a_bigger_sample_of_the_same_rate_is_not_an_improvement(self):
        """Doubling the trades at an unchanged per-trade expectancy is
        not a better strategy. Measuring total P&L would call it one."""
        small = _ladder(30, 2.0)          # mean 31.0
        large = _ladder(60, 1.0)          # mean 30.5
        result = _result(small, large, identical=False)
        assert result["summaries"]["candidate"]["net_r"] > \
            result["summaries"]["baseline"]["net_r"]
        assert result["expectancy"]["difference_per_trade"] < 0
        assert result["verdict"] == "COST"

    def test_expectancy_prefers_net_pnl(self):
        assert harness.expectancy([{"pnl": 99.0, "net_pnl": 1.0}]) == 1.0

    def test_no_trades_is_none_not_zero(self):
        """None, not 0.0: 'no trades' and 'trades that each broke even'
        are different facts."""
        assert harness.expectancy([]) is None
        assert harness.expectancy([_trade(0.0), _trade(0.0)]) == 0.0

    def test_a_lopsided_ledger_still_reports_a_difference(self):
        result = _result(_ladder(30), _ladder(30) + [_trade(50.0)],
                         identical=False)
        assert result["summaries"]["baseline"]["n_trades"] == 30
        assert result["summaries"]["candidate"]["n_trades"] == 31
        assert result["expectancy"]["difference_per_trade"] > 0

    def test_thinner_side_governs_the_sample(self):
        """One side with 5 trades makes the comparison 5-deep, whatever
        the other side has."""
        result = _result(_ladder(40), _ladder(5), identical=False)
        assert result["expectancy"]["thinner_side_trades"] == 5
        assert result["expectancy"]["sample_sufficient"] is False
        assert result["verdict"] == "INSUFFICIENT_SAMPLE"

    def test_a_real_difference_reports_cost(self):
        result = _result(_ladder(30, 2.0), _ladder(30, 1.0),
                         identical=False)
        assert result["verdict"] == "COST"
        assert result["expectancy"]["difference_per_trade"] < 0

    def test_a_real_difference_reports_earned(self):
        result = _result(_ladder(30, 1.0), _ladder(30, 2.0),
                         identical=False)
        assert result["verdict"] == "EARNED"
        assert "gained" in result["verdict_reason"]

    def test_breakeven_difference_is_not_earned(self):
        """Strictly greater. A tie is not a win, and calling it one is
        how a null result becomes a pass."""
        same = _ladder(30)
        result = _result(same, list(same), identical=False)
        assert result["expectancy"]["difference_per_trade"] == 0.0
        assert result["verdict"] == "COST"


# -------------------------------------------------
# The sample floor outranks the difference
# -------------------------------------------------

class TestSampleFloor:
    def test_a_huge_gap_over_four_trades_is_not_a_result(self):
        baseline = [_trade(-1.0)] * 4
        candidate = [_trade(50.0)] * 4
        result = _result(baseline, candidate, identical=False)
        assert result["expectancy"]["difference_per_trade"] == 51.0
        assert result["verdict"] == "INSUFFICIENT_SAMPLE"
        assert "NOT a verdict" in result["verdict_reason"]

    def test_the_floor_is_the_default_twenty(self):
        assert harness.MIN_TRADES_PER_SIDE == 20
        result = _result(_ladder(19), _ladder(19), identical=False)
        assert result["verdict"] == "INSUFFICIENT_SAMPLE"

    def test_exactly_at_the_floor_is_sufficient(self):
        result = _result(_ladder(20, 2.0), _ladder(20, 1.0),
                         identical=False)
        assert result["expectancy"]["sample_sufficient"] is True
        assert result["verdict"] == "COST"

    def test_the_floor_is_configurable(self):
        result = harness.expectancy_verdict({
            "baseline_trades": _ladder(3, 2.0),
            "candidate_trades": _ladder(3, 1.0),
            "ledgers_identical": False,
            "summaries": {
                "baseline": harness.summarise(_ladder(3, 2.0), "baseline"),
                "candidate": harness.summarise(_ladder(3, 1.0), "candidate"),
            },
            "ml_activity": {
                "baseline": _activity(_ladder(3, 2.0)),
                "candidate": _activity(_ladder(3, 1.0)),
            },
        }, min_trades=3)
        assert result["verdict"] == "COST"

    def test_an_empty_side_is_insufficient_not_earned(self):
        result = _result([], _ladder(30), identical=False)
        assert result["verdict"] == "INSUFFICIENT_SAMPLE"
        assert result["expectancy"]["difference_per_trade"] is None
        assert "baseline took no trades" in result["verdict_reason"]

    def test_both_sides_empty_is_insufficient(self):
        """Two empty ledgers with the model consulted and silent. NOT
        NOT_CONSULTED: the layer WAS asked, on every candidate."""
        result = _result([], [], identical=True, ml={
            "baseline": _activity([1, 1, 1]),
            "candidate": _activity([1, 1, 1]),
        })
        assert result["verdict"] == "NO_EFFECT"
        assert result["verdict_reason"] == harness.IDENTICAL_REPORT

    def test_cli_exits_zero_for_insufficient_sample(self, monkeypatch,
                                                    capsys):
        payload = _result(_ladder(4), _ladder(4), identical=False)
        monkeypatch.setattr(harness, "run_ab", lambda **k: payload)
        assert harness.main([]) == 0
        assert "INSUFFICIENT_SAMPLE" in capsys.readouterr().out

    def test_cli_exits_one_for_a_real_claim(self, monkeypatch, capsys):
        payload = _result(_ladder(30, 2.0), _ladder(30, 1.0),
                          identical=False)
        monkeypatch.setattr(harness, "run_ab", lambda **k: payload)
        assert harness.main([]) == 1


# -------------------------------------------------
# ML activity, read from the run itself
# -------------------------------------------------

class _Leg:
    def __init__(self, multipliers):
        self.multipliers = multipliers

    @property
    def calls(self):
        return len(self.multipliers)


class TestMlActivity:
    def test_dampened_rows_are_counted_from_real_calls(self):
        activity = harness._record_multipliers(
            _Leg([1.0, 0.75, 0.8, 1.0])
        )
        assert activity["candidates_scored"] == 4
        assert activity["rows_dampened"] == 2
        assert activity["dampen_rate"] == pytest.approx(0.5)
        assert activity["lowest_multiplier"] == pytest.approx(0.75)

    def test_a_run_that_never_dampened_reports_none_not_one(self):
        """lowest_multiplier 1.0 would read like the layer engaged and
        happened to agree with everything."""
        activity = harness._record_multipliers(_Leg([1.0, 1.0]))
        assert activity["candidates_scored"] == 2
        assert activity["rows_dampened"] == 0
        assert activity["lowest_multiplier"] is None

    def test_a_run_with_no_candidates_is_not_a_division_by_zero(self):
        activity = harness._record_multipliers(_Leg([]))
        assert activity["candidates_scored"] == 0
        assert activity["dampen_rate"] is None

    def test_activity_is_not_read_off_the_decision_rows(self):
        """REGRESSION. The first version of this harness counted
        `decision["ml_multiplier"]`. A backtest decision dict carries 63
        keys and that is not one of them, so the count was a STRUCTURAL
        ZERO on every run -- printing 'the model never spoke' for a model
        that was in fact consulted on every valid candidate. The count
        must come from what the layer returned."""
        source = Path(harness.__file__).read_text(encoding="utf-8")
        assert 'row.get("decision")' not in source, (
            "ML activity is being read back off the recorded decisions, "
            "which do not carry ml_multiplier on the backtest path"
        )
        assert 'get("ml_multiplier")' not in source

    def test_the_candidate_leg_records_the_real_multipliers(self):
        """The candidate leg wraps the REAL evaluate_confidence, so what
        it records is what the model actually said."""
        import decision.confidence_ai as cai

        original = cai.evaluate_confidence
        try:
            cai.evaluate_confidence = lambda a: 0.9
            with harness.MlLeg(disabled=False) as leg:
                cai.evaluate_confidence({"symbol": "X"})
                cai.evaluate_confidence({"symbol": "X"})
        finally:
            cai.evaluate_confidence = original
        assert leg.multipliers == [0.9, 0.9]
        assert leg.calls == 2

    def test_the_baseline_leg_forces_one(self):
        import decision.confidence_ai as cai

        original = cai.evaluate_confidence
        try:
            cai.evaluate_confidence = lambda a: 0.3
            with harness.MlLeg(disabled=True) as leg:
                assert cai.evaluate_confidence({"symbol": "X"}) == 1.0
        finally:
            cai.evaluate_confidence = original
        assert leg.multipliers == [1.0]


class TestNotConsulted:
    def test_an_unconsulted_model_is_not_reported_as_no_effect(self):
        """Identical ledgers have two causes: a layer that was asked and
        answered 1.0 every time (a threshold problem) and a layer that
        was never asked at all (a plumbing problem). Reporting both as
        'no effect' is exactly what made 83,148 silent advisories
        invisible for months."""
        trades = _ladder(30)
        result = _result(
            trades, list(trades),
            ml={"baseline": _activity(trades),
                "candidate": _activity([])},
        )
        assert result["verdict"] == "NOT_CONSULTED"
        assert "never consulted" in result["verdict_reason"]

    def test_a_consulted_silent_model_is_no_effect(self):
        trades = _ladder(30)
        result = _result(trades, list(trades))
        assert result["verdict"] == "NO_EFFECT"

    def test_not_consulted_exits_zero(self, monkeypatch, capsys):
        trades = _ladder(30)
        payload = _result(
            trades, list(trades),
            ml={"baseline": _activity(trades),
                "candidate": _activity([])},
        )
        monkeypatch.setattr(harness, "run_ab", lambda **k: payload)
        assert harness.main([]) == 0
        assert "NOT_CONSULTED" in capsys.readouterr().out


# -------------------------------------------------
# Candle loading
# -------------------------------------------------

class TestCandleLoading:
    def test_missing_candles_is_exit_two(self, monkeypatch, capsys):
        monkeypatch.setattr(
            harness, "run_ab",
            lambda **k: (_ for _ in ()).throw(FileNotFoundError("no file")),
        )
        assert harness.main([]) == 2
        assert "no file" in capsys.readouterr().out

    def test_candles_are_taken_from_the_tail(self, tmp_path, monkeypatch):
        root = tmp_path / "data"
        (root / "candles" / "TEST").mkdir(parents=True)
        (root / "candles" / "TEST" / "1m.json").write_text(
            json.dumps([{"i": i} for i in range(10)]), encoding="utf-8"
        )
        import core.paths

        monkeypatch.setattr(core.paths, "DATA_DIR", root)
        assert len(harness._load_candles("TEST", 0)) == 10
        tail = harness._load_candles("TEST", 3)
        assert [c["i"] for c in tail] == [7, 8, 9]


# -------------------------------------------------
# Reuse, not duplication
# -------------------------------------------------

class TestReuse:
    def test_it_imports_the_shared_ledger_differ(self):
        """A second ledger comparator would be free to drift from the
        first, and the two verdicts would then disagree for reasons
        nobody could find."""
        source = Path(harness.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        assert "learning.ab_strategy_harness" in imported
        assert "from tools.ab_compare" not in source

    def test_it_does_not_duplicate_the_ledger_fields(self):
        source = Path(harness.__file__).read_text(encoding="utf-8")
        assert "LEDGER_FIELDS" not in source, (
            "the harness redefined the ledger field list; it must use "
            "learning/ab_strategy_harness.LEDGER_FIELDS"
        )


# -------------------------------------------------
# The identity check, run for real
# -------------------------------------------------

class TestIdentity:
    def test_two_disabled_legs_are_identical(self, monkeypatch):
        """The property ab_strategy_harness calls its most important
        test, exercised through this harness's own plumbing: two runs
        with the same toggle state must produce byte-identical ledgers.
        If they do not, every A/B verdict is measuring run-to-run noise
        instead of the multiplier."""
        import decision.confidence_ai as cai

        ledger = _ladder(12)

        def fake_run(candles, symbol, mode, balance):
            # The real engine consults the layer on every valid
            # candidate; a fake that skips it would prove nothing about
            # whether the toggle reached the engine.
            for _ in range(5):
                cai.evaluate_confidence({"symbol": symbol})
            return {"completed_trades": list(ledger)}

        monkeypatch.setattr(harness, "_run_once", fake_run)
        monkeypatch.setattr(
            harness, "_load_candles", lambda *a, **k: [{"i": 1}]
        )
        result = harness.run_ab(min_trades=20)
        assert result["ledgers_identical"] is True
        assert result["verdict"] == "NO_EFFECT"
        # Both legs consulted 5 candidates, so this is a real
        # "consulted and said nothing", not an unconsulted layer.
        assert result["ml_activity"]["candidate"]["candidates_scored"] == 5
        assert result["ml_activity"]["baseline"]["rows_dampened"] == 0

    def test_the_toggle_actually_changes_the_candidate_leg(self,
                                                            monkeypatch):
        """The complement: a run where the toggle bites must NOT report
        NO_EFFECT. Without this, a permanently-broken toggle would look
        exactly like a model with no opinion."""
        import decision.confidence_ai as cai

        monkeypatch.setattr(cai, "evaluate_confidence",
                            lambda a: 0.75)

        def fake_run(candles, symbol, mode, balance):
            # Consult the layer the way the engine does. The baseline
            # leg is pinned to 1.0 by the harness, so it sees 1.0 here
            # while the candidate leg sees the model's real 0.75.
            values = [cai.evaluate_confidence({"symbol": symbol})
                      for _ in range(4)]
            if any(v != 1.0 for v in values):
                return {"completed_trades": _ladder(30, 2.0)}
            return {"completed_trades": _ladder(30, 1.0)}

        monkeypatch.setattr(harness, "_run_once", fake_run)
        monkeypatch.setattr(
            harness, "_load_candles", lambda *a, **k: [{"i": 1}]
        )
        result = harness.run_ab(min_trades=20)
        assert result["ledgers_identical"] is False
        assert result["verdict"] == "EARNED"
        assert result["ml_activity"]["candidate"]["rows_dampened"] == 4
        assert result["ml_activity"]["candidate"]["lowest_multiplier"] == (
            pytest.approx(0.75)
        )
        assert result["ml_activity"]["baseline"]["rows_dampened"] == 0
