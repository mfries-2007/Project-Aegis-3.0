"""The backtest audit must catch the failures that make a result unread.

An export is a number with no provenance. Nothing else in the repo asks
whether a published export can still be trusted, so the failure mode is
silent: a file from before the fee model was recorded looks exactly like
one from today, and the two are not comparable.

That is not hypothetical. Measured on this tree, four of twelve exports
carry NO cost_model block -- so nothing in them records what fee rate
produced the result -- and two of those four show a positive net P&L.
One more is a zero-trade run sitting in a file named `_latest`.

So these tests are about DETECTION: each one builds the exact shape of
the defect found in the real directory and pins that the auditor calls
it, rather than passing it.
"""

import json

import pytest

from tools import backtest_audit


def _export(tmp_path, name, **overrides):
    data = {
        "instrument": "BTCUSD",
        "mode": "SCALP",
        "cost_model": {
            "entry_taker_rate": backtest_audit.LIST_TAKER_RATE,
            "exit_rate": backtest_audit.LIST_TAKER_RATE,
            "maker_fill_probability": 0.0,
        },
        "summary": {
            "starting_balance": 50.0,
            "net_pnl": -9.63,
            "long_trades": 112,
            "short_trades": 60,
            "fee_share_of_move": 151.82,
            "profit_factor": 0.911,
        },
        "code_fingerprint": {"revision_short": "abc1234"},
    }
    data.update(overrides)
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class TestUnauditableExports:
    def test_missing_cost_model_is_flagged(self, tmp_path):
        path = _export(tmp_path, "X_latest.json")
        path.write_text(
            json.dumps({"summary": {"net_pnl": -1.0}}), encoding="utf-8"
        )
        row = backtest_audit.audit_file(path)
        assert row["verdict"] == backtest_audit.UNAUDITABLE
        assert any("cost_model" in p for p in row["problems"])

    def test_profitable_but_unauditable_says_so_loudly(self, tmp_path):
        """The attractive number is exactly the dangerous one."""
        path = _export(
            tmp_path, "X_latest.json",
            summary={"net_pnl": 9.41, "long_trades": 106},
        )
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                '"cost_model"', '"x"'
            ),
            encoding="utf-8",
        )
        row = backtest_audit.audit_file(path)
        assert row["verdict"] == backtest_audit.UNAUDITABLE
        assert any("POSITIVE NET P&L" in p for p in row["problems"])

    def test_a_cost_model_present_is_auditable(self, tmp_path):
        row = backtest_audit.audit_file(_export(tmp_path, "X_latest.json"))
        assert row["verdict"] == backtest_audit.OK
        assert row["cost_model"] is not None


class TestEmptyRuns:
    def test_zero_trades_is_not_a_result(self, tmp_path):
        path = _export(
            tmp_path, "X_latest.json",
            summary={"net_pnl": 0.0, "long_trades": 0, "short_trades": 0},
        )
        row = backtest_audit.audit_file(path)
        assert row["verdict"] == backtest_audit.EMPTY
        assert any("zero trades" in p for p in row["problems"])

    def test_trade_count_reads_either_shape(self, tmp_path):
        """Older exports have no total_trades; long+short must sum."""
        path = _export(
            tmp_path, "X_latest.json",
            summary={"net_pnl": 1.0, "long_trades": 112, "short_trades": 60},
        )
        assert backtest_audit.audit_file(path)["trades"] == 172
        path2 = _export(
            tmp_path, "Y_latest.json",
            summary={"net_pnl": 1.0, "total_trades": 7},
        )
        assert backtest_audit.audit_file(path2)["trades"] == 7


class TestFeeTier:
    def test_a_discounted_export_is_reported_as_non_comparable(
        self, tmp_path
    ):
        """Exports at a different tier are not comparable with list ones,
        and the tool says so rather than silently ranking them together."""
        path = _export(
            tmp_path, "X_latest.json",
            cost_model={"entry_taker_rate": backtest_audit.LIST_TAKER_RATE * 0.6},
        )
        row = backtest_audit.audit_file(path)
        assert any("NOT the current list rate" in n for n in row["notes"])

    def test_list_rate_export_is_silent_about_tier(self, tmp_path):
        row = backtest_audit.audit_file(_export(tmp_path, "X_latest.json"))
        assert not any("list rate" in n for n in row["notes"])


class TestCodeRevision:
    def test_different_revision_is_noted(self, tmp_path):
        path = _export(
            tmp_path, "X_latest.json",
            code_fingerprint={"revision_short": "old9999"},
        )
        row = backtest_audit.audit_file(
            path, {"revision_short": "new1234"}
        )
        assert row["code_matches_now"] is False
        assert any("not evidence about the code running today" in n
                   for n in row["notes"])

    def test_same_revision_matches(self, tmp_path):
        path = _export(
            tmp_path, "X_latest.json",
            code_fingerprint={"revision_short": "new1234"},
        )
        row = backtest_audit.audit_file(
            path, {"revision_short": "new1234"}
        )
        assert row["code_matches_now"] is True

    def test_missing_fingerprint_is_noted_not_assumed_fresh(self, tmp_path):
        path = _export(tmp_path, "X_latest.json", code_fingerprint=None)
        row = backtest_audit.audit_file(path, {"revision_short": "new1234"})
        assert any("predates revision stamping" in n for n in row["notes"])
        assert row["code_matches_now"] is None, (
            "an unstamped export must not be reported as matching"
        )


class TestNeverInvents:
    def test_unreadable_file_is_a_finding_not_a_crash(self, tmp_path):
        path = tmp_path / "X_latest.json"
        path.write_text("{not json", encoding="utf-8")
        row = backtest_audit.audit_file(path)
        assert row["verdict"] == backtest_audit.UNAUDITABLE
        assert any("unreadable" in p for p in row["problems"])

    def test_missing_summary_fields_are_none_not_zero(self, tmp_path):
        path = _export(tmp_path, "X_latest.json", summary={})
        row = backtest_audit.audit_file(path)
        assert row["net_pnl"] is None
        assert row["fee_share_of_move"] is None
        assert row["trades"] is None

    def test_no_files_is_informational_not_a_pass_claim(self, tmp_path):
        result = backtest_audit.audit_directory(tmp_path)
        assert result["exports"] == 0
        assert result["informational_only"] is True


class TestDirectoryAndExit:
    def test_unreadable_directory_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            backtest_audit.audit_directory(tmp_path / "nope")

    def test_unauditable_anywhere_means_not_informational(self, tmp_path):
        _export(tmp_path, "A_latest.json")
        bad = _export(
            tmp_path, "B_latest.json",
            summary={"net_pnl": 5.0, "long_trades": 3, "short_trades": 0},
        )
        bad.write_text(
            json.dumps({"summary": {"net_pnl": 5.0}}), encoding="utf-8"
        )
        result = backtest_audit.audit_directory(tmp_path)
        assert result["informational_only"] is False

    def test_render_never_blames_a_good_result(self, tmp_path):
        _export(tmp_path, "A_latest.json")
        text = backtest_audit.render(
            backtest_audit.audit_directory(tmp_path)
        )
        assert "AUDITABLE" in text
        assert "AUDITABLE. An export you cannot audit" not in text


class TestCommandRunsAsAScript:
    def _run(self, *argv, cwd):
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        return subprocess.run(
            [sys.executable, "-X", "utf8",
             str(root / "tools" / "backtest_audit.py"), *argv],
            cwd=str(cwd), capture_output=True, text=True, timeout=300,
        )

    def test_runs_as_a_plain_script_from_any_cwd(self, tmp_path):
        result = self._run("--dir", str(tmp_path), cwd=tmp_path)
        assert "Traceback" not in result.stderr, result.stderr
        assert "ModuleNotFoundError" not in result.stderr
        assert "BACKTEST EXPORT AUDIT" in result.stdout

    def test_json_mode_is_machine_readable(self, tmp_path):
        _export(tmp_path, "A_latest.json")
        result = self._run(
            "--dir", str(tmp_path), "--json", cwd=tmp_path
        )
        payload = json.loads(result.stdout)
        assert payload["exports"] == 1
        assert payload["rows"][0]["verdict"] == "ok"