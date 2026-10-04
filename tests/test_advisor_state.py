"""
The live ML state a panel renders, tested against synthetic journals.

`learning/advisor_state.py` exists because a multiplier sitting at 1.0
forever reads like a tuned parameter that happens to be neutral. On
this tree it is not: the advisor was consulted 83,148 times, moved
nothing, and trusted nothing. The panel must be able to say THAT, and
the tests here pin the two rules that keep it from lying in the other
direction -- the "never advised" flag has to clear the moment the
model speaks, and an unmeasured drift has to read as unmeasured rather
than as stable.

Every test writes its own journals into tmp_path. Nothing here reads
the live 23MB corpus, because a test that depends on 23MB of real
history breaks every time the bot trades and passes for reasons that
have nothing to do with the code.
"""

import ast as _ast
import ast
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from learning import advisor_state as ast_  # noqa: E402


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def _write_json(path, payload):
    """A single JSON document -- NOT _write(), which iterates its
    argument and would write one quoted KEY per line for a dict."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _advice(strategy="S", side="BUY", verdict="no_evidence", multiplier=1.0,
            trusted=False, probability=None, symbol="BTCUSD"):
    return {
        "time": "2026-10-04T00:00:00+00:00",
        "symbol": symbol, "strategy": strategy, "side": side,
        "regime": "TRENDING_BULL", "verdict": verdict,
        "model_trusted": trusted, "probability": probability,
        "multiplier": multiplier, "basis": "strategy+side",
        "matches": 40, "expectancy_r": 0.3,
    }


def _trade(strategy="S", side="BUY", pnl=1.0):
    return {
        "timestamp": "2026-10-04T01:00:00+00:00",
        "symbol": "BTCUSD", "strategy": strategy,
        "recommendation": side, "market_regime": "TRENDING_BULL",
        "outcome": "WIN", "realized_pnl": pnl, "record_id": "r1",
    }


def _drift_report(drifted=True, null_mean=0.41, threshold=0.30):
    return {
        "latest": {
            "drifted": drifted, "null_mean": null_mean,
            "threshold": threshold, "at": "2026-10-04T00:00:00+00:00",
        }
    }


@pytest.fixture
def tree(tmp_path):
    """(advisories, journal, drift_report) all inside tmp_path."""
    return (
        tmp_path / "advisories.jsonl",
        tmp_path / "trades.jsonl",
        tmp_path / "drift_report.json",
    )


# Captured at import so a test that monkeypatches advisory_state() to
# steer _main() can still build a REAL state dict through _state()
# without recursing through its own stub.
_REAL_STATE = ast_.advisory_state


def _state(tree, **kwargs):
    adv, jnl, drift = tree
    kwargs.setdefault("advisory_path", adv)
    kwargs.setdefault("journal_path", jnl)
    kwargs.setdefault("drift_path", drift)
    return _REAL_STATE(**kwargs)


# -------------------------------------------------
# Availability: the panel must always have something
# -------------------------------------------------

class TestAvailability:
    def test_missing_advisory_file_is_unavailable_not_an_error(self, tmp_path):
        state = ast_.advisory_state(
            advisory_path=tmp_path / "nope.jsonl",
            journal_path=tmp_path / "trades.jsonl",
            drift_path=tmp_path / "drift.json",
        )
        assert state == {"available": False}
        assert "path" not in state, (
            "unavailable state still leaked a path; _main formats it and "
            "would print 'no advisory journal at None'"
        )

    def test_empty_file_is_available_with_zero_rows(self, tree):
        adv, jnl, drift = tree
        adv.write_text("", encoding="utf-8")
        state = _state(tree)
        assert state["available"] is True
        assert state["advisories"] == 0
        # Zero advisories is not a corpus of silence -- there was nothing
        # to be silent about.
        assert state["never_advised"] is False
        assert state["trusted_rate"] is None, (
            "dividing by zero rows produced a rate"
        )

    def test_main_reports_missing_journal_as_exit_2(self, monkeypatch,
                                                   capsys):
        monkeypatch.setattr(
            ast_,
            "advisory_state",
            lambda *a, **k: {"available": False, "path": "some/path.jsonl"},
        )
        assert ast_._main() == 2
        assert "some/path.jsonl" in capsys.readouterr().out


# -------------------------------------------------
# never_advised: two conditions, both required
# -------------------------------------------------

class TestNeverAdvised:
    def test_silence_is_flagged(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice() for _ in range(50)])
        _write(jnl, [_trade() for _ in range(30)])
        _write_json(drift, _drift_report())
        state = _state(tree)
        assert state["never_advised"] is True
        assert state["rows_moved"] == 0
        assert state["verdict"] == "INCONCLUSIVE"

    def test_a_moved_multiplier_clears_it(self, tree):
        """The flag must be falsifiable. One row that actually spoke is
        enough to disprove 'never advised'."""
        adv, jnl, drift = tree
        rows = [_advice() for _ in range(20)]
        rows.append(_advice(verdict="favour", multiplier=0.5, trusted=True,
                            probability=0.7))
        _write(adv, rows)
        _write(jnl, [_trade()])
        state = _state(tree)
        assert state["never_advised"] is False
        assert state["rows_moved"] == 1
        assert state["rows_with_probability"] == 1
        assert state["trusted_rate"] == pytest.approx(1 / 21)

    def test_a_trusted_but_neutral_row_also_clears_it(self, tree):
        """Belief without action is still the model speaking. Collapsing
        this into 'never advised' would make the operator chase a
        threshold problem they already fixed."""
        adv, jnl, drift = tree
        rows = [_advice() for _ in range(20)]
        rows.append(_advice(trusted=True))
        _write(adv, rows)
        _write(jnl, [_trade()])
        state = _state(tree)
        assert state["rows_moved"] == 0
        assert state["never_advised"] is False

    def test_a_zero_probability_still_counts_as_carried(self, tree):
        """0.0 is falsy. A truthiness test would drop it, and a row
        where the model says 'no chance of this working' would be
        indistinguishable from a row with no opinion -- which is
        exactly the confusion this whole section exists to end."""
        adv, jnl, drift = tree
        _write(adv, [_advice(probability=0.0)])
        _write(jnl, [_trade()])
        assert _state(tree)["rows_with_probability"] == 1

    def test_never_advised_is_not_merely_a_multiplier_check(self, tree):
        """Pins the AND: a corpus of pure silence must not be cleared by
        an unrelated field."""
        adv, jnl, drift = tree
        _write(adv, [_advice() for _ in range(10)])
        _write(jnl, [_trade()])
        state = _state(tree)
        assert state["never_advised"] is True
        assert state["trusted"] == 0
        assert state["rows_moved"] == 0


# -------------------------------------------------
# Scorability: a tie is not a stance
# -------------------------------------------------

class TestScorable:
    def _fill(self, tree, verdicts, trades=30, min_trades=20):
        adv, jnl, drift = tree
        _write(adv, [_advice(verdict=v) for v in verdicts])
        _write(jnl, [_trade() for _ in range(trades)])
        return _state(tree, min_trades=min_trades)

    def test_a_lopsided_positive_bucket_is_scorable(self, tree):
        state = self._fill(tree, ["favour"] * 19 + ["no_evidence"])
        assert state["scored_buckets"] == 1
        assert state["verdict"] == "SCORABLE"

    def test_an_exact_tie_is_not_scorable(self, tree):
        """50/50 is a coin flip wearing a verdict's clothes. Counting it
        as an opinion would let a bucket with no signal inflate the
        scorable count."""
        state = self._fill(tree, ["favour"] * 10 + ["avoid"] * 10)
        assert state["scored_buckets"] == 0
        assert state["verdict"] == "INCONCLUSIVE"

    def test_a_refusal_dominant_bucket_is_not_scorable(self, tree):
        """"no_evidence" is the advisor declining. It cannot be scored
        against outcomes because it expresses nothing."""
        state = self._fill(tree, ["no_evidence"] * 30)
        assert state["scored_buckets"] == 0

    def test_too_few_trades_blocks_scorability(self, tree):
        state = self._fill(tree, ["favour"] * 30, trades=19, min_trades=20)
        assert state["scored_buckets"] == 0

    def test_the_threshold_is_configurable(self, tree):
        state = self._fill(tree, ["favour"] * 30, trades=19, min_trades=19)
        assert state["scored_buckets"] == 1

    def test_scoring_joins_on_strategy_and_side(self, tree):
        """A dominant verdict whose bucket has no trades at all is not
        scorable -- the advisories would be scored against nothing."""
        adv, jnl, drift = tree
        _write(adv, [_advice(strategy="A", side="BUY", verdict="favour")] * 30)
        _write(jnl, [_trade(strategy="B", side="SELL") for _ in range(30)])
        state = _state(tree)
        assert state["scored_buckets"] == 0
        assert state["trade_buckets"] == 1

    def test_side_is_case_normalised(self, tree):
        """The advisory journal and the trade journal disagree on case.
        A case-sensitive join would report 0 scorable forever."""
        adv, jnl, drift = tree
        _write(adv, [_advice(strategy="A", side="buy", verdict="favour")] * 30)
        _write(jnl, [_trade(strategy="A", side="BUY") for _ in range(30)])
        assert _state(tree)["scored_buckets"] == 1

    def test_negative_verdicts_count_as_stances(self, tree):
        state = self._fill(tree, ["avoid"] * 19 + ["no_evidence"])
        assert state["scored_buckets"] == 1

    def test_counts_are_reported_separately(self, tree):
        state = self._fill(tree, ["favour"] * 30)
        assert state["scored_buckets"] == 1
        assert state["advisory_buckets"] == 1
        assert state["trade_buckets"] == 1


# -------------------------------------------------
# Damaged input: a half-written journal is normal
# -------------------------------------------------

class TestDamagedInput:
    def test_unparseable_lines_are_counted_not_raised(self, tree):
        adv, jnl, drift = tree
        adv.write_text(
            json.dumps(_advice()) + "\n"
            + "{not json\n"
            + json.dumps(_advice()) + "\n",
            encoding="utf-8",
        )
        _write(jnl, [_trade() for _ in range(30)])
        state = _state(tree)
        assert state["advisories"] == 2
        assert state["unreadable"] == 1

    def test_blank_lines_are_skipped(self, tree):
        adv, jnl, drift = tree
        adv.write_text(
            "\n" + json.dumps(_advice()) + "\n\n", encoding="utf-8"
        )
        _write(jnl, [])
        state = _state(tree)
        assert state["advisories"] == 1
        assert state["unreadable"] == 0

    def test_a_damaged_trade_journal_degrades_to_zero(self, tree):
        """Unreadable trades must read as 'no evidence', not as a pass."""
        adv, jnl, drift = tree
        _write(adv, [_advice(verdict="favour") for _ in range(30)])
        jnl.write_text("garbage\n", encoding="utf-8")
        state = _state(tree)
        assert state["scored_buckets"] == 0
        assert state["trade_buckets"] == 0

    def test_a_missing_trade_journal_is_not_an_error(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice(verdict="favour") for _ in range(30)])
        state = _state(tree)
        assert state["available"] is True
        assert state["scored_buckets"] == 0


# -------------------------------------------------
# Drift: unmeasured is not stable
# -------------------------------------------------

class TestDrift:
    def test_a_measured_drift_reports_drifted(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, _drift_report(drifted=True))
        state = _state(tree)
        assert state["drift"]["available"] is True
        assert state["drift"]["drifted"] is True
        assert state["drift"]["null_mean"] == 0.41
        assert state["drift"]["threshold"] == 0.30

    def test_a_measured_stable_drift_reports_stable(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, _drift_report(drifted=False, null_mean=0.1))
        state = _state(tree)
        assert state["drift"]["drifted"] is False

    def test_a_missing_report_is_unavailable(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        state = _state(tree)
        assert state["drift"] == {"available": False}

    def test_a_damaged_report_is_unavailable(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        drift.write_text("{oops", encoding="utf-8")
        assert _state(tree)["drift"] == {"available": False}

    def test_a_report_without_latest_is_unavailable(self, tree):
        """A drift run that never completed. Calling this STABLE would be
        the same lie as a measured zero."""
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, {"history": []})
        assert _state(tree)["drift"] == {"available": False}

    def test_a_latest_that_is_not_a_mapping_is_unavailable(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, {"latest": []})
        assert _state(tree)["drift"] == {"available": False}

    def test_drifted_is_a_list_of_feature_names(self, tree):
        """The REAL data/learning/drift_report.json stores `drifted` as a
        list of feature names, not a boolean. bool() gives the right
        answer by luck and throws away the only actionable part."""
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, {"latest": {
            "drifted": ["tp_distance_atr", "stop_distance_atr"],
            "confidence_multiplier": 0.75, "eligible_rows": 46,
            "evaluated": True,
        }})
        state = _state(tree)["drift"]
        assert state["drifted"] is True
        assert state["drifted_features"] == [
            "stop_distance_atr", "tp_distance_atr",
        ]
        assert state["confidence_multiplier"] == 0.75
        assert state["eligible_rows"] == 46

    def test_an_empty_drift_list_reads_as_stable(self, tree):
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, {"latest": {"drifted": [], "evaluated": True}})
        state = _state(tree)["drift"]
        assert state["available"] is True
        assert state["drifted"] is False
        assert state["drifted_features"] == []

    def test_an_unevaluated_run_is_not_a_clean_result(self, tree):
        """`evaluated: false` means the run had too little data. Reading
        that as STABLE is the same lie as reading a missing report as
        stable."""
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write_json(drift, {"latest": {
            "drifted": [], "evaluated": False, "confidence_multiplier": 0.75,
        }})
        state = _state(tree)["drift"]
        assert state["available"] is False
        assert state["reason"] == "NOT EVALUATED"

    def test_main_says_not_measured_rather_than_stable(self, tree,
                                                     monkeypatch, capsys):
        adv, jnl, drift = tree
        _write(adv, [_advice() for _ in range(3)])
        monkeypatch.setattr(
            ast_, "advisory_state",
            lambda *a, **k: _state(tree),
        )
        assert ast_._main() == 0
        out = capsys.readouterr().out
        assert "NOT MEASURED" in out
        assert "STABLE" not in out

    def test_main_prints_the_never_advised_banner(self, tree, monkeypatch,
                                                 capsys):
        adv, jnl, drift = tree
        _write(adv, [_advice() for _ in range(3)])
        monkeypatch.setattr(
            ast_, "advisory_state", lambda *a, **k: _state(tree)
        )
        ast_._main()
        assert "THE MODEL HAS NEVER ADVISED" in capsys.readouterr().out

    def test_main_omits_the_banner_once_the_model_speaks(self, tree,
                                                          monkeypatch,
                                                          capsys):
        adv, jnl, drift = tree
        _write(adv, [_advice(multiplier=0.5, trusted=True, verdict="favour")])
        monkeypatch.setattr(
            ast_, "advisory_state", lambda *a, **k: _state(tree)
        )
        ast_._main()
        out = capsys.readouterr().out
        assert "THE MODEL HAS NEVER ADVISED" not in out
        assert "rows moved     1" in out


# -------------------------------------------------
# Cost discipline: one pass, not two
# -------------------------------------------------

class TestSinglePass:
    def test_buckets_are_collected_in_the_same_pass(self, tree, monkeypatch):
        """Re-opening the 23MB journal a second time took the panel
        refresh to 22s. This fails if _scan_advisories is split again or
        if advisory_state re-reads the file."""
        adv, jnl, drift = tree
        _write(adv, [_advice(verdict="favour") for _ in range(30)])
        _write(jnl, [_trade() for _ in range(30)])

        import builtins

        opened = []
        real_open = builtins.open

        def counting_open(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", counting_open)
        _state(tree)
        advisory_reads = [p for p in opened if p.endswith("advisories.jsonl")]
        assert len(advisory_reads) == 1, (
            f"advisory journal opened {len(advisory_reads)} times"
        )

    def test_buckets_are_not_exposed_to_the_caller(self, tree):
        """The internal per-bucket histogram is the expensive part of
        the scan and nothing outside needs it."""
        adv, jnl, drift = tree
        _write(adv, [_advice()])
        _write(jnl, [_trade()])
        assert "buckets" not in _state(tree)


# -------------------------------------------------
# Layering and import hygiene
# -------------------------------------------------

class TestLayering:
    def test_module_does_not_import_the_execution_layer(self):
        source = Path(ast_.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        offending = [
            name for name in imported
            if name.split(".")[0] == "execution"
        ]
        assert not offending, (
            f"learning/advisor_state imports {offending}; tests/"
            "test_execution_safety.py forbids reaching execution from "
            "learning/, app/, strategy/, decision/ or backtesting/"
        )

    def test_module_does_not_import_a_command_line_tool(self):
        """A panel must not import a CLI script: tools/ scripts print and
        exit, and this one has to stay side-effect free."""
        source = Path(ast_.__file__).read_text(encoding="utf-8")
        imported = set()
        for node in _ast.walk(_ast.parse(source)):
            if isinstance(node, _ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, _ast.ImportFrom) and node.module:
                imported.add(node.module)
        assert not [n for n in imported if n.split(".")[0] == "tools"], (
            f"learning/advisor_state imports {sorted(imported)}; a panel "
            "must not import a command-line script"
        )

    def test_importing_the_module_does_no_work(self):
        """Import side effects here would run a 23MB scan every time the
        panel module is imported."""
        import subprocess

        code = (
            "import sys; sys.path.insert(0, %r);"
            "import learning.advisor_state as m;"
            "print('IMPORTED')" % str(Path(__file__).resolve().parent.parent)
        )
        out = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code],
            capture_output=True, text=True, timeout=120,
        )
        assert out.returncode == 0, out.stderr
        assert out.stdout.strip() == "IMPORTED", (
            f"import printed {out.stdout!r}"
        )