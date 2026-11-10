"""Compact JSON export of a backtest run result.

The saved file keeps everything needed for evidence review and AI
learning (identity, summary metrics, strategy ranking with long/short
splits, walk-forward OOS summary, and the full factor-rich per-trade
ledger) and drops the two things that made saved runs tens of MB:

- per-candle decisions (80k candles -> tens of MB of noise)
- duplicate free-text validator output

Set ``--full`` style verbosity by passing ``include_decisions=True``.
"""

import json
import math
from pathlib import Path

from config.instruments import get_spec
from core.paths import DATA_DIR
from backtesting.dated_export import archive_export, trade_ranking
from backtesting.bootstrap import bootstrap_expectancy
from backtesting.condition_matrix import attach_condition_matrix
from backtesting.dataset_manifest import build_dataset_manifest
from core.code_fingerprint import code_fingerprint
from backtesting.experiment_registry import register_experiment


class HollowExportError(RuntimeError):
    """A run exported with a summary that contradicts its trade ledger.

    The 2026-09-27 incident: a fresh export wrote total_trades=0 and an
    EMPTY trade_summaries list while the engine log showed 9 trades —
    the file looked like a legitimate zero-trade run and silently
    poisoned downstream verdicts. An export must fail LOUDLY instead.
    """


def _guard_hollow_export(export, result):
    """Reject exports whose ledger contradicts the summary.

    An honest zero-trade run passes (both sides 0); a run whose
    summary claims trades but carries no trade_summaries (or vice
    versa) raises — that mismatch is what hollow files look like.
    """
    summary = export.get("summary") or {}
    total_trades = int(summary.get("total_trades") or 0)
    ledger = export.get("trade_summaries") or []
    if total_trades > 0 and not ledger:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"claims total_trades={total_trades} but trade_summaries is "
            f"EMPTY — refusing to write a hollow file (result keys: "
            f"{sorted((result or {}).keys())})"
        )
    if total_trades == 0 and len(ledger) > 0:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"carries {len(ledger)} trade_summaries but "
            f"total_trades=0 — summary/ledger mismatch"
        )
    # 2026-10-02 SECOND hollow shape: a fixture-quality result passed
    # the ledger check (1 trade, 1 row) but arrived with an INCOMPLETE
    # summary — win_rate absent, the written file a wall of nulls. A
    # real run always computes it. Refuse those.
    if total_trades > 0 and summary.get("win_rate") is None:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"claims total_trades={total_trades} but win_rate is missing "
            f"— the summary is incomplete; refusing hollow write"
        )


def _guard_export_statistics(export, ci):
    """Refuse to publish summary, ledger and bootstrap data from different runs."""
    summary = export.get("summary") or {}
    ledger = export.get("trade_summaries") or []
    ledger_count = len(ledger)
    summary_count = int(summary.get("total_trades") or 0)
    if summary_count != ledger_count:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"has summary.total_trades={summary_count} but carries "
            f"{ledger_count} trade_summaries"
        )

    ci_count = ci.get("trades")
    if ci_count != ledger_count:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"has expectancy_ci.trades={ci_count} but carries "
            f"{ledger_count} trade_summaries"
        )

    summary_expectancy = summary.get("expectancy")
    ci_expectancy = ci.get("expectancy")
    if ledger_count and summary_expectancy is not None:
        try:
            coherent = math.isclose(
                float(summary_expectancy),
                float(ci_expectancy),
                rel_tol=1e-6,
                abs_tol=1e-6,
            )
        except (TypeError, ValueError):
            coherent = False
        if not coherent:
            raise HollowExportError(
                f"export for {export.get('symbol')} {export.get('mode')} "
                f"has summary.expectancy={summary_expectancy!r} but "
                f"expectancy_ci.expectancy={ci_expectancy!r}"
            )


def _guard_candle_window(export, candles):
    """Reject a run that claims trades but was handed no candles.

    2026-10-02 REGRESSION, caught by round 7. An earlier version of
    this guard tested ``export["candles"]``, which is sourced from
    ``run["total_candles"]`` — a key the backtest engine has never
    emitted. So the field was None on EVERY export, historical and
    new alike, and the guard rejected all four round-7 legs (exit=1,
    no files written). The check passed against a field nobody
    populates; a guard that cannot distinguish healthy from hollow is
    worse than no guard, because it looks like it is working.

    The honest signal is the candle list the launcher actually
    handed ``save_run_export`` — that is the window the dataset
    manifest hashes, so if it is empty the manifest, the file hash and
    the reproducibility claim are all empty too.
    """
    summary = export.get("summary") or {}
    total_trades = int(summary.get("total_trades") or 0)
    if total_trades > 0 and candles is not None and len(candles) == 0:
        raise HollowExportError(
            f"export for {export.get('symbol')} {export.get('mode')} "
            f"claims total_trades={total_trades} but the caller passed "
            f"an EMPTY candle window — the dataset manifest would be "
            f"empty too; refusing hollow write"
        )


def build_export(result, include_decisions=False):
    """Reduce a BacktestRunner.run() result to a compact dict."""
    run = result.get("result", {})
    report = result.get("report", {})
    performance = result.get("strategy_performance", {})

    symbol = report.get("symbol") or run.get("symbol")
    spec = get_spec(symbol) if symbol else None

    export = {
        "symbol": symbol,
        "mode": report.get("mode") or run.get("mode"),
        "candles": run.get("total_candles"),
        "instrument": {
            "lot_size": spec.lot_size if spec else None,
            "tick_size": spec.tick_size if spec else None,
        },
        "summary": {
            key: report.get(key)
            for key in (
                "starting_balance",
                "ending_balance",
                "net_pnl",
                "return_percent",
                "total_trades",
                "total_decisions",
                "skipped",
                "wins",
                "losses",
                "breakeven",
                "win_rate",
                "long_trades",
                "short_trades",
                "long_wins",
                "long_losses",
                "long_pnl",
                "long_win_rate",
                "short_wins",
                "short_losses",
                "short_pnl",
                "short_win_rate",
                "total_r",
                "average_r",
                "profit_factor",
                "expectancy",
                "max_drawdown",
                "average_duration_minutes",
                "total_fees",
                "gross_pnl",
                "total_notional",
                "turnover",
                "fee_per_trade",
                "fee_share_of_move",
                "slippage_est",
            )
        },
        "strategy_stats": report.get("strategy_stats", {}),
        "strategy_ranking": performance.get("ranking", []),
        "trade_summaries": report.get("trade_summaries", []),
    }

    # The ASSUMPTIONS this run was made under (2026-10-02). Carried
    # from the engine's result so a saved export states whether the
    # entry leg was priced as taker/maker/rest and whether positions
    # were managed or binary — the two things that silently change
    # every number below without changing any line of the ledger.
    if run.get("cost_model"):
        export["cost_model"] = run["cost_model"]
    if run.get("exit_policy"):
        export["exit_policy"] = run["exit_policy"]

    if include_decisions:
        export["decisions"] = run.get("decisions", [])

    _guard_hollow_export(export, result)

    return export


def save_run_export(
    result,
    destination=None,
    include_decisions=False,
    candles=None,
    resolution=None,
    source_path=None,
    parameters=None,
    cost_model=None,
    research=None,
):
    """Write the compact export and register its reproducible experiment.

    Also computes the bootstrap expectancy CI and registers the run's
    headline claim in the experiment registry as
    result_summary.p_values["net_expectancy_positive"] = P(expectancy <=
    0). The multiple-testing audit (backtesting.multiple_testing) reads
    exactly this field, so every run automatically joins the BH family —
    no launcher can quietly avoid the correction.
    """
    export = build_export(result, include_decisions=include_decisions)
    if research:
        export["research"] = research

    # Candle-window check lives here, not in build_export: it needs the
    # caller's candle list, which build_export never sees. See
    # _guard_candle_window for the round-7 regression this replaces.
    _guard_candle_window(export, candles)

    # Registry claim + CI: the family audit needs p-values on every run.
    ci = bootstrap_expectancy(
        (result.get("report") or {}).get("trade_summaries") or []
    )
    _guard_export_statistics(export, ci)
    if ci.get("trades"):
        export["expectancy_ci"] = ci

    destination = destination or _default_path(export)

    manifest = build_dataset_manifest(
        candles or [],
        export.get("symbol"),
        resolution=resolution,
        source_path=source_path,
    )
    summary = dict(export.get("summary") or {})
    if ci.get("trades"):
        summary["p_values"] = {
            "net_expectancy_positive": ci.get("prob_expectancy_leq_zero", 1.0)
        }
    experiment_id, _registry_path = register_experiment(
        manifest=manifest,
        symbol=export.get("symbol"),
        mode=export.get("mode"),
        parameters=parameters,
        cost_model=cost_model or _default_cost_model(export),
        result_summary=summary,
        registry_dir=destination.parent / "experiments",
    )
    export["experiment_id"] = experiment_id
    export["dataset_manifest"] = manifest
    # P0-3: which code produced this number. HEAD alone cannot — two
    # rounds on different working trees report the same commit, which is
    # how the 2026-10-02 BTC swing cell ended up needing a written
    # "mixed-code baseline" caveat. source_hash closes that gap.
    export["code_fingerprint"] = code_fingerprint()
    export["trade_ranking"] = trade_ranking(
        export.get("trade_summaries") or []
    )
    # §4.2 is written in CONDITIONS, not in one aggregate expectancy: a
    # cell can be positive overall and bleed in the condition that did
    # not dominate the window. Attaching the slice here means every run
    # answers that question; a run without candles gets no matrix rather
    # than an empty one that reads like "no problem here".
    if candles:
        attach_condition_matrix(
            export,
            export.get("trade_summaries") or [],
            candles,
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(export, indent=2, sort_keys=True), encoding="utf-8"
    )
    # Round archive: same bytes under data/backtests/output/<dd-mm-yyyy_HHMM>/
    archive_export(export, destination)
    return destination


def _default_cost_model(export):
    """The cost model recorded for the experiment registry.

    Prefers the run's OWN cost_model block (entry/exit leg types, fill
    probability, the rates they resolve to) so two runs priced on
    different schedules are distinguishable in the registry. Falls
    back to the observed per-trade fee summary for results that
    predate backtesting/cost_model.py.
    """
    summary = export.get("summary", {})
    declared = export.get("cost_model")
    if declared:
        return {
            **declared,
            "fee_per_trade": summary.get("fee_per_trade"),
            "total_fees": summary.get("total_fees"),
            "slippage_est": summary.get("slippage_est"),
        }
    return {
        "fee_per_trade": summary.get("fee_per_trade"),
        "total_fees": summary.get("total_fees"),
        "slippage_est": summary.get("slippage_est"),
        "fee_instrument_source": "config.instruments",
    }


def _default_path(export):
    symbol = export.get("symbol") or "UNKNOWN"
    mode = export.get("mode") or "UNKNOWN"
    return DATA_DIR / "backtests" / f"{symbol}_{mode}_latest.json"
