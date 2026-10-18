"""The round may not record a leg whose export contradicts itself.

Two independent failures have been seen in saved exports:

  1. 2026-09-27 — a fresh export wrote `total_trades=0` with an EMPTY
     `trade_summaries` while the engine log showed 9 trades. The file
     looked like a legitimate zero-trade run.
  2. 2026-10-12 — three of four exports did not record the fee schedule
     that produced them (no `cost_model` block at all on one).

A round result is a number someone later trades on, so the runner has to
refuse both shapes. These tests pin that:

  * a self-consistent export that records the schedule is accepted;
  * an export whose summary disagrees with its own ledger is refused, and
    the refusing reason names the disagreement;
  * an export that does not record the assumed schedule is refused even
    when its ledger is internally perfect.

The fixture is synthetic and hermetic on purpose: it builds an export that
satisfies the verifier (including the live code fingerprint and a registry
entry) inside tmp_path, so the test cannot rot when a round overwrites a
real `*_latest.json` — the exact way the demo-autopilot roster pin rotted.
"""

import json
import re
from pathlib import Path

import pytest

from core.code_fingerprint import code_fingerprint
from config.instruments import get_spec
from tools import run_xrp_doge_offer_round as round_tool
from tools import verify_run_export as verifier

SYMBOL = "XRPUSD"
MODE = "SWING"
EXP_NAME = "XRPUSD_SWING_latest.json"


def _ledger():
    """Two trades whose balance chain closes exactly."""
    spec = get_spec(SYMBOL)
    rows = []
    balance = 100.0
    trades = (("Order Block", 2.0, 1.0, 200), ("Momentum", -1.0, -0.5, 400))
    for i, (strategy, pnl, r_multiple, opened) in enumerate(trades, start=1):
        gross = pnl + 0.2
        after = balance + pnl
        rows.append({
            "symbol": SYMBOL, "strategy": strategy, "pnl": pnl,
            "gross_pnl": gross, "total_fees": 0.2, "r_multiple": r_multiple,
            "opened_at": opened, "closed_at": opened + 60,
            "balance_before": balance, "balance_after": after,
            "side": "BUY", "exit_reason": "TAKE PROFIT",
        })
        balance = after
    assert spec is not None
    return rows, balance


def _export(*, offer=True, entry_leg="maker", break_ledger=False,
            stale_revision=False):
    rows, ending = _ledger()
    pnl = [r["pnl"] for r in rows]
    n = len(rows)
    wins = [p for p in pnl if p > 0]
    expectancy = sum(pnl) / n
    if offer:
        entry_rate, exit_rate, round_trip = 0.000236, 0.0, 0.000236
    else:
        entry_rate, exit_rate, round_trip = 0.00059, 0.00059, 0.00118
    spec = get_spec(SYMBOL)
    export = {
        "symbol": SYMBOL,
        "mode": MODE,
        "candles": 43201,
        "instrument": {"lot_size": spec.lot_size, "tick_size": spec.tick_size},
        "summary": {
            "starting_balance": 100.0,
            "ending_balance": ending,
            "net_pnl": sum(pnl),
            "return_percent": sum(pnl),
            "total_trades": n,
            "wins": len(wins),
            "losses": n - len(wins),
            "breakeven": 0,
            "win_rate": round(100.0 * len(wins) / n, 2),
            "total_r": sum(r["r_multiple"] for r in rows),
            "average_r": sum(r["r_multiple"] for r in rows) / n,
            "profit_factor": sum(p for p in pnl if p > 0) / abs(sum(p for p in pnl if p <= 0)),
            "expectancy": expectancy,
            "max_drawdown": 1.0,
            "gross_pnl": sum(r["gross_pnl"] for r in rows),
            "total_fees": sum(r["total_fees"] for r in rows),
        },
        "strategy_ranking": [
            {"rank": 1, "strategy": name,
             "trades": sum(1 for r in rows if r["strategy"] == name),
             "win_rate": 50.0, "average_r": 0.0,
             "profit_factor": 1.0,
             "pnl": sum(r["pnl"] for r in rows if r["strategy"] == name)}
            for name in sorted({r["strategy"] for r in rows})
        ],
        "trade_summaries": rows,
        "trade_ranking": {"best": [{"pnl": max(pnl), "strategy": "Order Block"}]},
        "expectancy_ci": {
            "trades": n, "expectancy": expectancy, "ci_lower": expectancy - 1.0,
            "ci_upper": expectancy + 1.0, "confidence": 0.95, "iterations": 10000,
            "prob_expectancy_leq_zero": 0.25,
        },
        "cost_model": {
            "entry_leg": entry_leg, "exit_leg": "taker", "scalper_offer": offer,
            "round_trip_rate": round_trip, "expected_entry_rate": entry_rate,
            "exit_rate": exit_rate, "leg_type_source": "backtesting.cost_model",
            "fee_instrument_source": "config.instruments",
        },
        "exit_policy": {"exit_model": "binary"},
        "dataset_manifest": {
            "candle_count": 43201, "candle_hash": "a" * 64, "manifest_hash": "b" * 64,
            "code_revision": "0" * 40, "symbol": SYMBOL, "resolution": "1m",
            "exchange": "Delta Exchange", "timezone": "UTC",
        },
        "code_fingerprint": (
            # A fingerprint that cannot equal the live one. Provenance
            # drift has to be reproducible in a tmp_path that is not a
            # git checkout -- otherwise the revision check is silently
            # SKIPPED there and a test of the split proves nothing.
            {"fingerprint": "deadbeef+not-this-tree", "dirty": True}
            if stale_revision else code_fingerprint()
        ),
        "research": {
            "baselines": {
                "buy_and_hold": {"pnl": 0.0}, "no_trade": {"pnl": 0.0},
                "simple_trend": {"pnl": 0.0}, "random_entry": {"pnl": 0.0},
            },
            "bootstrap": {"note": "x" * 900},
            "sensitivity": {"note": "y" * 900},
            "regime_adjusted": {"note": "z" * 900},
        },
    }
    if break_ledger:
        # The 2026-09-27 shape: the summary claims trades the ledger
        # does not carry.
        export["summary"]["total_trades"] = n + 3
    return export


def _write_fixture(tmp_path, export, experiment_id="testexp0001"):
    """Write the export, its registry entry and a byte-identical archive."""
    exports = tmp_path / "data" / "backtests"
    registry = exports / "experiments"
    archive = exports / "output" / "test round"
    registry.mkdir(parents=True, exist_ok=True)
    archive.mkdir(parents=True, exist_ok=True)
    export["experiment_id"] = experiment_id
    blob = json.dumps(export, indent=2, sort_keys=True)
    path = exports / EXP_NAME
    path.write_text(blob, encoding="utf-8")
    (archive / EXP_NAME).write_text(blob, encoding="utf-8")
    (registry / f"{experiment_id}.json").write_text(json.dumps({
        "experiment_id": experiment_id,
        "symbol": SYMBOL,
        "mode": MODE,
        "result_summary": {
            "total_trades": export["summary"]["total_trades"],
            "expectancy": export["summary"]["expectancy"],
            "p_values": {"net_expectancy_positive":
                         export["expectancy_ci"]["prob_expectancy_leq_zero"]},
        },
        "dataset_manifest": export["dataset_manifest"],
        "cost_model": export["cost_model"],
    }), encoding="utf-8")
    return path


def test_a_consistent_export_that_records_the_schedule_passes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_fixture(tmp_path, _export())
    monkeypatch.setattr(round_tool, "EXPORT_DIR", tmp_path / "data" / "backtests")

    ok, detail = round_tool.verify_export(EXP_NAME)

    assert ok is True, detail
    assert detail["self_consistency"].startswith("PASS ("), detail
    assert detail["trades"] == 2 and detail["entry_leg"] == "maker"
    # The leg line reports which revision produced the numbers, so drift
    # is visible in the round log instead of being a silent pass.
    assert detail["revision"] in ("current",) or detail["revision"].startswith("DRIFT:"), detail


def test_an_export_whose_summary_contradicts_its_ledger_is_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_fixture(tmp_path, _export(break_ledger=True))
    monkeypatch.setattr(round_tool, "EXPORT_DIR", tmp_path / "data" / "backtests")

    ok, detail = round_tool.verify_export(EXP_NAME)

    assert ok is False, "a hollow/mismatched export must not be recorded"
    assert "contradicts itself" in detail, detail
    assert "summary.total_trades == len(trade_summaries)" in detail, detail


def test_an_export_that_hides_its_schedule_is_refused_even_when_self_consistent(
    tmp_path, monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    _write_fixture(tmp_path, _export(offer=False, entry_leg="taker"))
    monkeypatch.setattr(round_tool, "EXPORT_DIR", tmp_path / "data" / "backtests")

    ok, detail = round_tool.verify_export(EXP_NAME)

    assert ok is False, "the round must refuse a file whose schedule it cannot see"
    assert "offer NOT recorded" in detail or "entry leg not maker" in detail, detail


def test_verify_export_file_is_re_runnable_in_one_process(tmp_path, monkeypatch):
    """A round verifies several legs in ONE process.

    The check counters are module globals, so a first failing leg used to
    poison every later leg's result -- and a clean leg reported as broken
    is the same wasted afternoon in the other direction.
    """
    monkeypatch.chdir(tmp_path)
    bad_path = _write_fixture(tmp_path, _export(break_ledger=True), "badexp0001")
    bad_ok, bad = verifier.verify_export_file(bad_path)
    assert bad_ok is False and bad["failures"]

    # Second call, same process: the failures must NOT accumulate.
    again_ok, again = verifier.verify_export_file(bad_path)
    assert again_ok is False
    assert again["failures"] == bad["failures"], (again["failures"], bad["failures"])


def test_the_verifier_reports_a_missing_file_instead_of_raising(tmp_path):
    """A library caller should get an answer, not a traceback."""
    ok, detail = verifier.verify_export_file(tmp_path / "nope.json")

    assert ok is False
    assert detail["failures"] == [f"export file not found: {tmp_path / 'nope.json'}"], detail


# ---------------------------------------------------------------------
# the gate has to tell two different faults apart
# ---------------------------------------------------------------------

def test_revision_drift_is_reported_but_is_not_a_contradiction(tmp_path, monkeypatch):
    """A coherent export from a moved revision: drift, not a contradiction.

    This is the state five of six saved exports are in right now -- they
    are internally perfect and predate the current HEAD. A gate that
    cannot tell that from "the file contradicts itself" fires on every
    leg of every round, and a gate that cries wolf gets muted.
    """
    monkeypatch.chdir(tmp_path)
    path = _write_fixture(tmp_path, _export(stale_revision=True))

    strict_ok, strict = verifier.verify_export_file(path, require_current_revision=True)
    assert strict_ok is False, "the default stays strict about the revision"
    assert strict["self_consistency_failures"] == [], strict
    assert strict["provenance_failures"], strict

    drift_ok, drift = verifier.verify_export_file(
        path, require_current_revision=False)
    assert drift_ok is True, drift["output"]
    assert drift["self_consistency_failures"] == []
    assert "code_fingerprint == the tree as it stands now" in drift["provenance_failures"]


def test_a_contradiction_is_refused_even_when_drift_is_allowed(tmp_path, monkeypatch):
    """The point of the split: drift is tolerable, a lie is not."""
    monkeypatch.chdir(tmp_path)
    path = _write_fixture(tmp_path, _export(stale_revision=True, break_ledger=True))

    ok, detail = verifier.verify_export_file(path, require_current_revision=False)

    assert ok is False, "allowing drift must not allow a self-contradiction"
    assert "summary.total_trades == len(trade_summaries)" in detail["self_consistency_failures"], detail


def test_the_round_runner_gates_the_export_before_it_records_the_round():
    """The daily round is the thing that RECORDS a leg as a result.

    `data/backtests/output/.round_done_<date>` is what the watchdog's
    catch-up checks, so withholding it is the only honest way to say
    "today's round produced no recorded result". These assertions are on
    the script's own text because the alternative -- running a six-hour
    four-leg round to watch it refuse a marker -- is not a test.
    """
    text = (Path(__file__).resolve().parent.parent
            / "backtest_output" / "run_round.sh").read_text(encoding="utf-8")

    assert "tools.verify_run_export" in text, "the round must call the verifier"
    assert "--allow-revision-drift" in text, (
        "the round gates on self-consistency; revision drift is reported"
    )
    assert text.count("_latest.json") >= 4, "every leg row must name its export"
    assert "ROUND_GATE_FAILED=1" in text, "a failed leg must be able to refuse the round"

    gate = text.index("ROUND_GATE_FAILED=1")
    refusal = text.index("ROUND_GATE_FAILED:-0", gate)
    # The WRITE of the marker, not the comment above it that names it.
    marker = text.index('> "data/backtests/output/.round_done_', refusal)
    assert gate < refusal < marker, (
        "order matters: the gate sets the flag, the round refuses on it, "
        "and only then is the completion marker written"
    )
    tail = text[refusal:marker]
    assert re.search(r"exit\s+1", tail), "refusing the marker must exit non-zero"


def test_the_gate_names_the_export_each_launcher_actually_writes():
    """A leg row whose export name drifted from its launcher would verify
    a DIFFERENT leg's file -- and pass, because that file is fine."""
    root = Path(__file__).resolve().parent.parent
    text = (root / "backtest_output" / "run_round.sh").read_text(encoding="utf-8")
    rows = re.findall(
        r"launch_[a-z_]+ : \S+ : ([A-Z]+)_([A-Z]+)_latest\.json", text)
    assert len(rows) >= 4, rows
    for symbol, mode in rows:
        module_stem = f"launch_{symbol[:3].lower()}_{mode.lower()}"
        assert module_stem in text, f"{symbol} {mode}: no {module_stem} launcher in the round"
