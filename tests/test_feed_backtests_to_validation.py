"""Feeding backtests through validation must not launder a fault into a result.

Two faults shipped in this tool while it was being written, and both
produced a calm, confident, WRONG answer rather than an error. That is
the whole reason these tests exist:

1. ``source="backtest_export"`` silently fell through
   ``validate_with_out_of_sample``'s ``else`` branch to the PAPER
   normaliser, which filters on ``status == "CLOSED"``. Export rows have
   no such key, so all 850 trades were dropped and the tool printed
   "NONE approved" — an all-clear on a result that was never computed.

2. The report shapes are incompatible. ``generate_strategy_scorecard``
   reads ``report["groups"][k]["metrics"]``; ``validate_with_out_of_sample``
   returns ``{k: {in_sample, out_of_sample}}``. Passing one to the other
   yields an all-zeros scorecard without raising.

And one more that is a correctness question rather than a crash: an
in-sample win rate is not evidence about unseen trades. The scorecard
must come from the out-of-sample half.
"""

import json

import pytest

from tools import feed_backtests_to_validation as feed


def _trade(**over):
    trade = {
        "symbol": "BTCUSD", "strategy": "BTC Donchian Breakout",
        "timeframe": "5m", "side": "BUY", "entry": 59000.0,
        "exit": 60000.0, "stop_loss": 58000.0, "take_profit": 61000.0,
        "quantity": 0.001, "pnl": 10.0, "r_multiple": 1.0,
        "closed_at": 1782885840, "regime": "trending",
    }
    trade.update(over)
    return trade


def _export(tmp_path, name="BTCUSD_SCALP_latest.json", trades=None):
    payload = {
        "instrument": "BTCUSD",
        "mode": "SCALP",
        "trade_summaries": [_trade() for _ in (trades or [1] * 40)],
    }
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class TestMappingDoesNotSilentlyDrop:
    def test_export_rows_map_onto_the_fields_the_normaliser_reads(
        self, tmp_path
    ):
        """entry/exit/pnl on an export become entry_price/exit_price/
        realized_pnl. Without this every record normalises to 0.0 and is
        then filtered out for having no exit price."""
        rows, error = feed.load_export_trades(_export(tmp_path))
        assert error is None
        assert len(rows) == 40
        row = rows[0]
        assert row["entry_price"] == 59000.0
        assert row["exit_price"] == 60000.0
        assert row["realized_pnl"] == 10.0

    def test_mapped_rows_survive_the_pipeline_filter(self, tmp_path):
        """The pipeline keeps rows with exit_price > 0."""
        rows, _ = feed.load_export_trades(_export(tmp_path))
        assert all(r["exit_price"] > 0 for r in rows)

    def test_records_reach_validation_actually(self, tmp_path):
        _export(tmp_path)
        records, empty, problems = feed.collect_records(tmp_path)
        assert len(records) == 40
        assert not problems
        assert not empty
        report, scorecard, _ = feed.run_validation(records)
        assert report, "pipeline produced an empty report"
        assert scorecard, "pipeline produced an empty scorecard"
        assert sum(e["in_sample_trades"] + e["trades"] for e in scorecard) \
            == 40, "trades went missing between mapping and scoring"

    def test_empty_report_raises_instead_of_reporting_none_approved(
        self, tmp_path
    ):
        """The failure that motivated this: a dropped-all-records run must
        not render as a confident 'nothing passed'."""
        with pytest.raises(ValueError):
            feed.run_validation([])


class TestPolicyDefaults:
    def test_tool_default_matches_the_policy(self):
        """A drifted default is a silent policy change."""
        import inspect

        from backtesting.validation_pipeline import P0_2_NOMINAL_WIN_RATE

        default = inspect.signature(
            feed.run_validation
        ).parameters["min_win_rate"].default
        assert default == P0_2_NOMINAL_WIN_RATE
        assert default == 80.0


class TestScorecardIsOutOfSample:
    def _halves(self, is_trades, oos_trades, is_wr=90.0, oos_wr=30.0):
        return {
            "S|BTCUSD": {
                "in_sample": {"metrics": {"trades": is_trades,
                                          "win_rate": is_wr}},
                "out_of_sample": {"metrics": {"trades": oos_trades,
                                              "win_rate": oos_wr}},
                "consistent": False,
            }
        }

    def test_scores_the_oos_half_not_the_in_sample_half(self):
        """A 90% in-sample / 30% out-of-sample setup is a 30% setup."""
        card = feed._oos_scorecard(self._halves(100, 40))
        entry = card[0]
        assert entry["win_rate"] == pytest.approx(30.0)
        assert entry["in_sample_trades"] == 100
        assert entry["trades"] == 40

    def test_a_high_in_sample_rate_cannot_approve_a_setup(self, tmp_path):
        """This is the real-money trap: fitting on the same data you
        score on always looks good."""
        _export(tmp_path, trades=[1] * 40)
        records, _, _ = feed.collect_records(tmp_path)
        _report, _card, approved = feed.run_validation(
            records, min_win_rate=30.0,
        )
        # Whatever the split decided, an approval list may only contain
        # entries that were validated out of sample.
        for entry in approved:
            assert entry["validated"] is True
            assert entry["trades"] > 0, (
                "a setup with no out-of-sample trades was approved"
            )

    def test_zero_oos_trades_is_unmeasured_not_validated(self):
        card = feed._oos_scorecard(self._halves(50, 0))
        assert card[0]["validated"] is False
        assert card[0]["trades"] == 0

    def test_non_dict_groups_do_not_crash_it(self):
        assert feed._oos_scorecard({"bad": "string", "n": 3}) == []


class TestEmptyAndBrokenExports:
    def test_empty_export_is_reported_not_skipped_silently(self, tmp_path):
        _export(tmp_path, "A_latest.json")
        (tmp_path / "B_latest.json").write_text(
            json.dumps({"trade_summaries": []}), encoding="utf-8"
        )
        _records, empty, _problems = feed.collect_records(tmp_path)
        assert empty == ["B_latest.json"], (
            "a run that produced no trades must be surfaced -- counting "
            "it as a clean zero lets a failed run look like no edge"
        )

    def test_unreadable_export_is_reported(self, tmp_path):
        (tmp_path / "C_latest.json").write_text("{not json", encoding="utf-8")
        _records, _empty, problems = feed.collect_records(tmp_path)
        assert problems and "C_latest.json" in problems[0]

    def test_no_trades_at_all_exits_one(self, tmp_path, capsys):
        assert feed.main(["--dir", str(tmp_path)]) == 1
        assert "No backtest trades" in capsys.readouterr().out


class TestApprovalIsEarned:
    def test_nothing_approved_exits_one(self, tmp_path):
        _export(tmp_path)
        records, _, _ = feed.collect_records(tmp_path)
        _report, _card, approved = feed.run_validation(records)
        # This corpus runs nowhere near 80% out of sample. The tool must
        # be willing to say so and exit non-zero.
        assert approved == []
        assert feed.main(["--dir", str(tmp_path)]) == 1

    def test_render_states_the_none_result_plainly(self, tmp_path):
        _export(tmp_path)
        records, empty, problems = feed.collect_records(tmp_path)
        _report, card, approved = feed.run_validation(records)
        text = feed.render(records, empty, problems, _report, card,
                           approved, 80.0)
        assert "NONE." in text
        assert "pipeline working" in text

    def test_render_shows_unmeasured_setups(self, tmp_path):
        _export(tmp_path)
        records, empty, problems = feed.collect_records(tmp_path)
        _report, card, approved = feed.run_validation(records)
        text = feed.render(records, empty, problems, _report, card,
                           approved, 80.0)
        assert "out-of-sample trades to score" in text


class TestCommandRunsAsAScript:
    def _run(self, *argv, cwd):
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        return subprocess.run(
            [sys.executable, "-X", "utf8",
             str(root / "tools" / "feed_backtests_to_validation.py"), *argv],
            cwd=str(cwd), capture_output=True, text=True, timeout=900,
        )

    def test_runs_as_a_plain_script_from_any_cwd(self, tmp_path):
        _export(tmp_path)
        result = self._run("--dir", str(tmp_path), cwd=tmp_path)
        assert "Traceback" not in result.stderr, result.stderr
        assert "ModuleNotFoundError" not in result.stderr
        assert "VALIDATION PIPELINE" in result.stdout
        assert result.returncode == 1, "nothing is approved on this corpus"

    def test_json_mode_is_machine_readable(self, tmp_path):
        _export(tmp_path)
        result = self._run(
            "--dir", str(tmp_path), "--json", cwd=tmp_path
        )
        payload = json.loads(result.stdout)
        assert payload["trades"] == 40
        assert isinstance(payload["scorecard"], list)
        # The CLI default must be the policy's number, not a stale copy.
        from backtesting.validation_pipeline import P0_2_NOMINAL_WIN_RATE

        assert payload["min_win_rate"] == P0_2_NOMINAL_WIN_RATE