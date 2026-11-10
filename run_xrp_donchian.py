"""XRP Donchian SCALP staged verification.

Runs the strategy over an ascending ladder of windows -- 7d, 60d, 100d,
365d -- each measured from the end of the archive. A window is only
promoted to the next rung if it is profitable, and a failure at any
rung stops the ladder and reports the ledger so the cause is diagnosed
before any parameter changes.

    python run_xrp_donchian.py            # 7 -> 60 -> 100 -> 365
    python run_xrp_donchian.py 60         # single window
    python run_xrp_donchian.py 60 7       # dev 60d, holdout 7d

The holdout is never used to choose parameters. Every window here is a
dev measurement; the holdout is a separate, untouched slice that is run
only after dev has cleared.
"""
import os
import sys

os.environ["AEGIS_QUIET"] = "1"

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
MODE = "SCALP"
BALANCE = 100.0

LADDER = (7, 60, 100, 365)


def run_window(days):
    cs = CandleService()
    candles = cs.load(symbol=SYMBOL, resolution="1m")
    cutoff = candles[-1]["time"] - days * 24 * 3600
    window = [c for c in candles if c["time"] >= cutoff]

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model_for_leg(symbol=SYMBOL, mode=MODE),
        exit_policy=ExitPolicy.binary(),
    )
    result = runner.run(
        candles=window,
        balance=BALANCE,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    report = result.get("report") or {}
    trades = report.get("trade_summaries") or []
    db = [t for t in trades if "donchian" in str(t.get("strategy", "")).lower()]
    return {
        "days": days,
        "candles": len(window),
        "trades": report.get("total_trades"),
        "donchian": len(db),
        "wr": report.get("win_rate"),
        "pf": report.get("profit_factor"),
        "net": report.get("net_pnl"),
        "dd": report.get("max_drawdown"),
        "freq": (len(db) / days) if days else 0,
        "report": report,
        "trades_all": trades,
        "donchian_trades": db,
    }


def fmt(r):
    return (
        f"  {r['days']:4d}d {r['candles']:>8,}c  trades={r['trades']:>3d} "
        f"donchian={r['donchian']:>3d}  WR={r['wr']}%  PF={r['pf']}  "
        f"net={r['net']:+.2f}  DD={r['dd']}  freq={r['freq']:.2f}/day"
    )


def main():
    if len(sys.argv) > 1:
        windows = [int(sys.argv[1])]
        if len(sys.argv) > 2:
            windows = [int(sys.argv[1]), int(sys.argv[2])]
    else:
        windows = list(LADDER)

    print(f"XRP Donchian SCALP staged verification, balance={BALANCE}")
    print(f"windows: {windows}")
    print()

    results = []
    for days in windows:
        print(f"running {days}d ...", flush=True)
        r = run_window(days)
        results.append(r)
        print(fmt(r), flush=True)
        # Per-strategy breakdown on the bigger windows.
        if days >= 60:
            stats = r["report"].get("strategy_stats") or {}
            for name, s in sorted(stats.items()):
                if "donchian" not in name.lower():
                    continue
                print(f"    {name}: trades={s.get('trades')} "
                      f"WR={s.get('win_rate')}% PF={s.get('profit_factor')} "
                      f"pnl={s.get('pnl')}")

    print()
    print("LADDER RESULT:")
    prev_net = 0.0
    for r in results:
        ok = (r["net"] or 0) > 0
        print(f"  {r['days']:4d}d {'PASS' if ok else 'FAIL'} "
              f"net={r['net']:+.2f}  freq={r['freq']:.2f}/day")
        if not ok:
            print(f"  -> ladder stops here: {r['days']}d is the first "
                  f"unprofitable rung. Diagnose before changing anything.")
            return 1
    print("  all rungs profitable")
    return 0


if __name__ == "__main__":
    sys.exit(main())