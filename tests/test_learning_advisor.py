"""The local advisor must answer, or refuse to -- never improvise.

WHAT THIS PINS
--------------
`learning/advisor.py` is the answering layer over a model that is
currently NOT trusted: ship=false, 46 eligible rows, an out-of-sample
AUC that does not beat its own shuffled-label null baseline. That is the
exact situation where an advisory tool is most tempted to dress a number
up as a prediction, and where doing so would be worst -- a person would
act on it.

So the tests below are mostly about refusals:

* a probability is never invented when the model is not trusted;
* a loose analogue match (symbol only) is reported but can NEVER drive
  a verdict, no matter how good its expectancy looks;
* the verdict is the WORST of model and database, never the best;
* ``None`` never degrades into 0.0 -- "no data" and "measured zero" are
  different facts and the whole project refuses to conflate them;
* the advisory call never raises into the decision loop;
* caching must not change an answer, only its cost.
"""

import json

import pytest

from learning import advisor


def _trade(trade_id, symbol="BTCUSD", strategy="CHOCH", side="LONG",
           r=1.0, pnl=10.0, result="WIN", source="paper"):
    return {
        "trade_id": trade_id,
        "symbol": symbol,
        "strategy": strategy,
        "side": side,
        "regime": "trending",
        "r_multiple": r,
        "pnl": pnl,
        "result": result,
        "closed_at": f"2026-09-{(int(trade_id[-2:]) % 28) + 1:02d}T00:00:00",
        "source": source,
    }


def _many(n=25, **kw):
    return [_trade(f"t{i:02d}", **kw) for i in range(n)]


@pytest.fixture(autouse=True)
def _clean_cache():
    advisor.reset_cache()
    yield
    advisor.reset_cache()


class TestModelNeverInvents:
    def test_unshipped_model_reports_no_probability(self):
        result = advisor.model_verdict({"symbol": "BTCUSD"})
        if not result["trusted"]:
            assert result["probability"] is None, (
                "a probability was produced for a model that is not "
                "trusted -- that is a fabricated prediction"
            )

    def test_reason_is_always_present_when_untrusted(self):
        result = advisor.model_verdict({"symbol": "BTCUSD"})
        if not result["trusted"]:
            assert result["reason"]

    def test_ship_reasons_are_verbatim_not_paraphrased(self):
        """A paraphrase can drift away from the gate it claims to report."""
        result = advisor.model_verdict({"symbol": "BTCUSD"})
        metadata = advisor._load_metadata()
        assert result["ship_reasons"] == list(
            metadata.get("ship_reasons") or []
        )

    def test_untrusted_model_still_passes_the_decision_through(self):
        """Dampen-only: not shipping must mean 1.0, never a veto."""
        result = advisor.model_verdict({"symbol": "BTCUSD"})
        if not result["trusted"]:
            assert result["multiplier"] == 1.0

    def test_bad_metadata_does_not_raise(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            advisor, "MODEL_METADATA_PATH", tmp_path / "missing.json"
        )
        assert advisor.model_verdict({"symbol": "BTCUSD"})["probability"] is None


class TestAnaloguesLadder:
    def test_prefers_the_most_specific_basis(self):
        records = _many(5) + _many(3, side="SHORT") + _many(2, symbol="ETHUSD")
        out = advisor.analogues(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=records,
        )
        assert out["basis"] == "symbol+strategy+side"
        assert out["matches"] == 5

    def test_falls_down_the_ladder_when_nothing_matches(self):
        records = _many(4, symbol="ETHUSD", side="SHORT")
        out = advisor.analogues(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=records,
        )
        # symbol+strategy+side -> strategy+side -> symbol+side -> strategy
        # -> symbol. "CHOCH" exists on ETHUSD/SHORT, so it lands there.
        assert out["basis"] == "strategy"
        assert out["matches"] == 4

    def test_no_matches_is_reported_not_zeroed(self):
        out = advisor.analogues(
            {"symbol": "DOGEUSD", "strategy": "FVG", "side": "SHORT"},
            records=_many(5),
        )
        assert out["matches"] == 0
        assert out["win_rate"] is None
        assert out["expectancy_r"] is None
        assert out["reason"]

    def test_side_comparison_is_case_insensitive(self):
        records = _many(3, side="long")
        out = advisor.analogues(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=records,
        )
        assert out["matches"] == 3

    def test_unknown_result_is_counted_not_assumed(self):
        records = _many(3, result=None, pnl=None, r=None)
        out = advisor.analogues(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=records,
        )
        assert out["unknown_result"] == 3
        assert out["win_rate"] is None, (
            "undecided trades must not be scored as losses or wins"
        )


class TestLooseMatchesCannotDriveAVerdict:
    """The bug this exists to stop: 28 trades of ANY strategy on a
    symbol producing a confident SUPPORTED verdict."""

    def test_symbol_only_match_never_supports(self):
        records = _many(40, strategy="CHOCH", side="LONG")
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "FVG", "side": "SHORT"},
            records=records,
        )
        assert result["database"]["basis"] == "strategy" or \
            result["database"]["basis"] == "symbol"
        assert result["verdict"] != "supported"

    def test_loose_basis_raises_a_warning(self):
        records = _many(40, strategy="CHOCH", side="LONG")
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "FVG", "side": "SHORT"},
            records=records,
        )
        assert any("loose basis" in w for w in result["warnings"])

    def test_a_gorgeous_expectancy_on_a_loose_basis_is_still_refused(self):
        """+5R per trade on 40 unrelated trades is still not evidence."""
        records = _many(40, strategy="CHOCH", side="LONG", r=5.0)
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "FVG", "side": "SHORT"},
            records=records,
        )
        assert result["database"]["expectancy_r"] == pytest.approx(5.0)
        assert result["verdict"] == "insufficient_evidence"

    def test_tight_basis_with_positive_expectancy_can_support(self):
        """The gate must not be one-way, or it can never open."""
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=_many(30, r=1.0),
        )
        assert result["database"]["basis"] == "symbol+strategy+side"
        assert result["verdict"] == "supported"

    def test_negative_expectancy_avoids_even_on_a_tight_basis(self):
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=_many(30, r=-0.5),
        )
        assert result["verdict"] == "avoid"


class TestVerdictIsWorstNotBest:
    def test_bearish_model_dampens_a_good_database(self, monkeypatch):
        monkeypatch.setattr(
            advisor, "model_verdict",
            lambda a=None: {"trusted": True, "probability": 0.1,
                            "multiplier": 0.8, "ship": True,
                            "eligible_rows": 500, "oos_auc": 0.9,
                            "null_model": {}, "drift": {},
                            "ship_reasons": [], "trained_at": None,
                            "reason": None},
        )
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=_many(30, r=1.0),
        )
        assert result["verdict"] == "caution", (
            "a confident-bearish model must not be overruled by a good "
            "historical average"
        )

    def test_no_evidence_is_its_own_verdict(self):
        result = advisor.advise(
            {"symbol": "ZZZUSD", "strategy": "NOPE", "side": "LONG"},
            records=_many(5, symbol="BTCUSD"),
        )
        assert result["verdict"] == "no_evidence"


class TestWarningsCarryTheGatesState:
    def test_untrusted_model_always_warns(self, monkeypatch):
        monkeypatch.setattr(
            advisor, "model_verdict",
            lambda a=None: {"trusted": False, "probability": None,
                            "multiplier": 1.0, "ship": False,
                            "eligible_rows": 10, "oos_auc": 0.5,
                            "null_model": {}, "drift": {},
                            "ship_reasons": [], "trained_at": None,
                            "reason": "gated"},
        )
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=_many(30),
        )
        assert any("NOT trusted" in w for w in result["warnings"])

    def test_always_advisory_only(self):
        result = advisor.advise(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"},
            records=_many(3),
        )
        assert result["advisory_only"] is True


class TestNeverRaises:
    @pytest.mark.parametrize("bad", [None, {}, {"symbol": None}, "junk", 42])
    def test_advise_survives_junk_input(self, bad):
        assert isinstance(advisor.advise(bad), dict)

    def test_record_advice_survives_an_unwritable_path(self, tmp_path):
        blocker = tmp_path / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")
        assert advisor.record_advice(
            {"symbol": "BTCUSD"}, path=blocker / "sub" / "a.jsonl"
        ) is None

    def test_explain_handles_a_bare_dict(self):
        assert advisor.explain({})


class TestCacheChangesCostNotAnswers:
    def test_repeated_calls_agree(self):
        query = {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"}
        first = advisor.analogues(query)
        advisor.reset_cache()
        second = advisor.analogues(query)
        assert first["matches"] == second["matches"]
        assert first["basis"] == second["basis"]

    def test_records_are_reused_not_reread(self, monkeypatch):
        calls = []
        original = advisor._load_records

        def counting():
            calls.append(1)
            return original()

        monkeypatch.setattr(advisor, "_load_records", counting)
        for _ in range(5):
            advisor.analogues(
                {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG"}
            )
        assert len(calls) <= 2, f"store re-read {len(calls)} times in 5 calls"


class TestJournal:
    def test_row_is_complete_and_machine_readable(self, tmp_path):
        path = tmp_path / "adv.jsonl"
        advisor.record_advice(
            {"symbol": "BTCUSD", "strategy": "CHOCH", "side": "LONG",
             "regime": "trending"},
            path=path,
        )
        row = json.loads(path.read_text(encoding="utf-8").strip())
        for key in ("time", "symbol", "strategy", "side", "verdict",
                    "model_trusted", "multiplier", "basis", "matches"):
            assert key in row, key
        assert row["model_trusted"] is True or row["probability"] is None

    def test_appends_rather_than_overwrites(self, tmp_path):
        path = tmp_path / "adv.jsonl"
        for _ in range(3):
            advisor.record_advice({"symbol": "BTCUSD"}, path=path)
        assert len(
            [l for l in path.read_text(encoding="utf-8").splitlines() if l]
        ) == 3

    def test_a_never_trusted_model_cannot_be_journalled_as_confident(
        self, tmp_path
    ):
        path = tmp_path / "adv.jsonl"
        result = advisor.record_advice({"symbol": "BTCUSD"}, path=path)
        row = json.loads(path.read_text(encoding="utf-8").strip())
        if not result["model"]["trusted"]:
            assert row["probability"] is None


class TestFeedPathIsWired:
    """The end-to-end link: a candidate the engine produces must reach
    the advisor, and the row it writes must carry the keys the lookup
    actually needs.

    `symbol` is the trap. It arrives as an argument to
    `StrategyEngine.evaluate()`, NOT inside `analysis`, so a hook that
    copies `analysis` alone journals symbol=null on every row -- and a
    null symbol matches no historical trade, silently degrading every
    recorded answer to the loosest basis available. That shipped once
    here and is pinned below.
    """

    def test_engine_evaluation_writes_an_advisory_row(self, tmp_path):
        import json as _json

        from strategy.strategy_engine import StrategyEngine
        import learning.advisor as adv

        # The real fixture from tests/test_decay_engine.py, which is
        # known to clear the engine's gates and produce candidates. A
        # hand-built analysis does not: the gates reject it, no
        # candidate is created, and the hook correctly never fires --
        # which would make this test pass for the wrong reason.
        import sys
        from pathlib import Path as _Path

        sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from test_decay_engine import _vwap_analysis

        journal = tmp_path / "adv.jsonl"
        real_path = adv.ADVISORY_JOURNAL_PATH
        adv.ADVISORY_JOURNAL_PATH = journal
        try:
            StrategyEngine("BTCUSD").evaluate(
                _vwap_analysis(), symbol="BTCUSD"
            )
        finally:
            adv.ADVISORY_JOURNAL_PATH = real_path

        lines = [
            line for line in
            journal.read_text(encoding="utf-8").splitlines() if line
        ] if journal.exists() else []
        assert lines, (
            "StrategyEngine.evaluate() produced no advisory row -- the "
            "candidate never reached the model"
        )
        for line in lines:
            row = _json.loads(line)
            assert row["symbol"] == "BTCUSD", (
                "advisory journalled with symbol=%r; the symbol is an "
                "argument to evaluate() and must be threaded in "
                "explicitly or every lookup silently misses" % row["symbol"]
            )
            assert row["verdict"]
            assert "multiplier" in row

    def test_symbol_only_argument_is_still_threaded(self):
        """Regression guard for the exact defect: the symbol lives on
        the evaluate() argument, not inside analysis."""
        import inspect

        from strategy import strategy_engine

        source = inspect.getsource(strategy_engine)
        hook = source[source.find("ml_candidate = "):][:400]
        assert '"symbol"' in hook, (
            "the ML candidate no longer carries a symbol"
        )


class TestCommandRunsAsAScript:
    """A command that only starts under `python -m` is a command that
    does not start. Run as a plain script, sys.path[0] is tools/, so the
    project packages are not importable and the tool dies on startup.
    That is a real bug this project already shipped once."""

    def _run(self, *argv, cwd):
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        return subprocess.run(
            [sys.executable, "-X", "utf8",
             str(root / "tools" / "ask_model.py"), *argv],
            cwd=str(cwd), capture_output=True, text=True, timeout=300,
        )

    def test_answers_as_a_plain_script_from_any_cwd(self, tmp_path):
        result = self._run("--symbol", "BTCUSD", cwd=tmp_path)
        assert "Traceback" not in result.stderr, result.stderr
        assert "ModuleNotFoundError" not in result.stderr
        assert "VERDICT:" in result.stdout

    def test_json_mode_is_machine_readable(self, tmp_path):
        result = self._run("--symbol", "BTCUSD", "--json", cwd=tmp_path)
        payload = json.loads(result.stdout)
        assert set(payload) >= {"verdict", "model", "database", "warnings"}

    def test_an_impossible_query_exits_one_not_with_a_crash(self, tmp_path):
        result = self._run(
            "--symbol", "ZZZUSD", "--strategy", "NOPE", cwd=tmp_path
        )
        assert "Traceback" not in result.stderr
        assert result.returncode == 1
        assert "NO EVIDENCE" in result.stdout.upper()

    def test_no_arguments_is_a_usage_error_not_a_crash(self, tmp_path):
        result = self._run(cwd=tmp_path)
        assert "Traceback" not in result.stderr
        assert result.returncode == 1