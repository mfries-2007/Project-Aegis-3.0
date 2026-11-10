"""AEGIS XRPUSD SWING reversion round - 10d, 1m, walk-forward OOS.

Registered round for the 2026-11-02 reversion campaign. It exercises the
mean-reversion scoring authority (decision/reversion_confidence.py) plus
the reversion confirmation rules, and measures winrate / PF / fee share /
frequency on the same 10-day window the trend ladder used.

Every knob below is process-scoped: none of it is written to .env, and
the app never runs under these values.

    python tools/xrp_swing_reversion_10d.py [days] [offset_days]

``offset_days`` shifts the window that many days back from the newest
candle, so a long validation can be run as consecutive non-overlapping
slices (each one finishes inside a single tool call instead of being
killed mid-run by the session boundary).
"""

import os
import sys

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
OFFSET = int(sys.argv[2]) if len(sys.argv) > 2 else 0

# --- roster + admission -------------------------------------------------
os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join([
    "VWAP Reversion", "XRP VWAP Reversion",
    "RSI Reversion", "XRP RSI Reversion",
    "BB RSI Reversion", "XRP BB RSI Reversion",
])
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
# NOTE (2026-11-02): the RR floor must not sit ABOVE the target a round
# is testing. A 0.33R target filters at rr=0.33, so a 0.5 floor rejects
# 100% of its own candidates and the round reads "no trades" for a
# harness reason, not a strategy one (measured: 0 trades over 14401
# bars, every one killed by 'Trade filter rejected candidate'). Rounds
# that test a small target MUST pass AEGIS_MIN_RR themselves -- the
# registered 0.33R configuration uses 0.2.
os.environ.setdefault("AEGIS_MIN_RR", "0.5")
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_REVERSION_CONFIRM_BARS"] = "3"
os.environ.setdefault("AEGIS_REVERSION_MIN_SCORE", "45")

# --- verdict tiers over the reversion score -----------------------------
os.environ["AEGIS_SWING_GOOD_CONF"] = "45"
os.environ["AEGIS_SWING_CONV_CONF"] = "60"
os.environ["AEGIS_SWING_INST_CONF"] = "78"

# --- entry floor scoped to this cell (global .env floor is 80) ----------
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING"] = "45"

# --- geometry: a reversion book wins on target size, not on filters -----
os.environ.setdefault("AEGIS_SWING_MODE_GEOMETRY", "1")
os.environ.setdefault("AEGIS_SWING_TP_R_XRPUSD", "0.9")
os.environ.setdefault("AEGIS_SWING_STOP_ATR_MULT_XRPUSD", "2.5")
os.environ.setdefault("AEGIS_BACKTEST_ENTRY_LEG", "rest")

sys.path.insert(0, ".")

# --- research-scoped trade database ------------------------------------
# Rounds must not touch the live book: two problems otherwise, both real.
# (1) the app holds data/aegis.db in WAL while it runs, so a round hitting
#     it can abort with 'disk I/O error' before the first candle is read
#     (measured 2026-11-03: two consecutive 50d attempts died there);
# (2) a round's synthetic trades land in the same trades table the live
#     performance counters read, which is research leaking into live stats.
# Pointing the research process at its own file fixes both, and changes
# nothing about what the round measures.
from core.paths import DATA_DIR  # noqa: E402
from storage.database.trade_database import TradeDatabase  # noqa: E402

_RESEARCH_DB = DATA_DIR / "research" / "aegis_research.db"
_RESEARCH_DB.parent.mkdir(parents=True, exist_ok=True)
TradeDatabase.DB_PATH = _RESEARCH_DB

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import (  # noqa: E402
    BacktestRunner,
    run_walk_forward_for_run,
)
from backtesting.fold_walk_forward import print_walk_forward  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

SYMBOL = "XRPUSD"
MODE = "SWING"
BALANCE = 100.0


def main():
    head = sys.stdout
    _tag = (
        f"tp{os.environ.get('AEGIS_SWING_TP_R_XRPUSD', 'x')}"
        f"_st{os.environ.get('AEGIS_SWING_STOP_ATR_MULT_XRPUSD', 'x')}"
    ).replace(".", "p")
    _slice = f"_off{OFFSET}" if OFFSET else ""
    tail = open(
        os.path.join(
            "backtest_output",
            f"xrp_swing_reversion_{DAYS}d{_slice}_{_tag}_summary.txt",
        ),
        "w",
        buffering=1,
    )

    def out(*args, **kwargs):
        print(*args, file=head, **kwargs)
        print(*args, file=tail, **kwargs)

    out(f"==== XRPUSD SWING reversion {DAYS}d offset {OFFSET}d (1m) ====")
    cost_model = cost_model_for_leg(symbol=SYMBOL, mode=MODE)
    out("cost model:", cost_model.label())
    out("tp_r:", os.environ.get("AEGIS_SWING_TP_R_XRPUSD"),
        "stop_atr:", os.environ.get("AEGIS_SWING_STOP_ATR_MULT_XRPUSD"))
    out("reversion_floor:", os.environ.get("AEGIS_REVERSION_MIN_SCORE"),
        "max_adx:", os.environ.get("AEGIS_REVERSION_MAX_ADX") or "off",
        "roster:", os.environ.get("AEGIS_RESEARCH_STRATEGIES"))

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )
    candles = CandleService().load(symbol=SYMBOL, resolution="1m")
    out("loaded 1m:", len(candles))
    if not candles:
        tail.close()
        return

    end = candles[-1]["time"] - OFFSET * 24 * 3600
    cutoff = end - DAYS * 24 * 3600
    window = [c for c in candles if cutoff <= c["time"] <= end]
    out(f"in {DAYS}d (offset {OFFSET}d):", len(window))

    result = runner.run(
        candles=window, balance=BALANCE, symbol=SYMBOL, trade_mode=MODE,
    )
    report = result.get("report") or {}
    if not report:
        out("NO REPORT")
        tail.close()
        return

    out("--- SUMMARY ---")
    for key in (
        "total_trades", "wins", "losses", "win_rate", "total_pnl",
        "average_r", "profit_factor", "expectancy", "max_drawdown",
        "gross_pnl", "total_fees", "fee_per_trade", "fee_share_of_move",
        "turnover", "skipped",
    ):
        out(f"{key} = {report.get(key)}")

    out("")
    out("--- PER STRATEGY ---")
    for name, stats in sorted((report.get("strategy_stats") or {}).items()):
        out(
            f"{name:26s} n={stats.get('trades'):>3} "
            f"WR={stats.get('win_rate')}% "
            f"pnl={stats.get('pnl'):.4f} r={stats.get('average_r')}"
        )

    out("")
    out("========== WALK-FORWARD (OOS) ==========")
    print_walk_forward(run_walk_forward_for_run(result), _print=out)

    # Gate counts: a round that reads "no trades" must be able to say
    # WHICH gate refused them, or the next round is guesswork.
    from decision.decision_engine import FUNNEL  # noqa: E402

    out("")
    out("--- GATES ---")
    for gate, count in sorted(FUNNEL.items()):
        if str(gate).startswith(("gate_", "reversion_")) and count:
            out(f"{gate} = {count}")

    out("")
    out("--- TRADES ---")
    for trade in report.get("trade_summaries") or []:
        out(
            f"{trade.get('strategy')} {trade.get('side')} "
            f"pnl={trade.get('pnl')} outcome={trade.get('outcome')}"
        )

    # One machine-readable line per slice, so several slices can be
    # aggregated into a single 50d verdict without re-running anything.
    out("SLICE " + repr({
        "days": DAYS,
        "offset": OFFSET,
        "symbol": SYMBOL,
        "trades": report.get("total_trades"),
        "wins": report.get("wins"),
        "losses": report.get("losses"),
        "win_rate": report.get("win_rate"),
        "profit_factor": report.get("profit_factor"),
        "average_r": report.get("average_r"),
        "total_pnl": report.get("total_pnl"),
        "fee_share_of_move": report.get("fee_share_of_move"),
        "max_drawdown": report.get("max_drawdown"),
        "bars": len(window),
    }))

    out("")
    out("==== DONE ====")
    tail.close()


if __name__ == "__main__":
    main()
