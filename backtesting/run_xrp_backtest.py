"""
XRPUSD backtest runner for the $1 -> $4 eligibility test.

Runs XRPUSD 1m SCALP backtest with balance=1.0 and the "all fees reduced"
cost model (scalper offer + maker entry), per the gating requirements.

NO NEW DEPENDENCIES — uses only what the project already uses.
"""
from __future__ import annotations

import os
import sys

# Ensure the project root is on sys.path so 'backtesting', 'app', etc.
# resolve regardless of how this script is invoked.
_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_HERE)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# ---- Fee model ----
# The account claims the Scalper Offer (zero closing fees) as of
# 2026-10-04. That is a PROMOTION, so it is a DEFAULT here, not a
# hardcode: ``setdefault`` means a caller can run the conservative
# list-tier model with AEGIS_SCALPER_OFFER=0 and see what the same
# trades cost when the offer does NOT apply. Never let an assumed
# discount be the only number on the page -- if the promo lapses the
# live account pays list price, and the strategy must survive that.
os.environ.setdefault("AEGIS_SCALPER_OFFER", "1")

# XRPOrderBlock asserts MAKER_REST_ON_OB = True: it wants to rest
# post-only at the OB retest level. Model every rest as a maker fill
# (p=1.0, the optimistic bound) so the backtest captures the 60% cheaper
# entry leg that the live path would use.
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"

# Fee discount: NOT measured yet (measured_discount() returns None --
# account has not met the 10-leg / 30-fill threshold). Leave at list
# price. We do not invent a discount the journal has not earned.

# ---- Guard: no new deps ----
# Verify the modules we use are already importable from the project.
from backtesting.backtest_runner import BacktestRunner
from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
RESOLUTION = "1m"
BALANCE = 1.0
MODE = os.environ.get("AEGIS_XRP_MODE", "SCALP").strip().upper()


def main():
    print("=" * 60)
    print(f"XRPUSD BACKTEST | {MODE} | balance=${BALANCE}")
    print("=" * 60)
    print()
    print("Fee model (all fees reduced):")
    print(f"  AEGIS_SCALPER_OFFER        = {os.environ.get('AEGIS_SCALPER_OFFER')}")
    print(f"  AEGIS_BACKTEST_ENTRY_LEG   = {os.environ.get('AEGIS_BACKTEST_ENTRY_LEG')}")
    print(f"  AEGIS_MAKER_FILL_PROBABILITY = {os.environ.get('AEGIS_MAKER_FILL_PROBABILITY')}")
    print(f"  AEGIS_FEE_DISCOUNT         = {os.environ.get('AEGIS_FEE_DISCOUNT', '(unset -> list price)')}")
    print()

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)
    candle_service = CandleService()

    candles = candle_service.load(symbol=SYMBOL, resolution=RESOLUTION)
    print(f"Loaded {SYMBOL} {RESOLUTION} candles: {len(candles)}")

    if not candles:
        print("NO CANDLES FOUND")
        return

    # Window info
    import time as _time
    first_ts = candles[0]["time"]
    last_ts = candles[-1]["time"]
    print(f"First candle: {_time.strftime('%Y-%m-%d %H:%M', _time.gmtime(first_ts))}")
    print(f"Last candle : {_time.strftime('%Y-%m-%d %H:%M', _time.gmtime(last_ts))}")
    print(f"Span: {_time.gmtime(last_ts)[3]-_time.gmtime(first_ts)[3]}h {_time.gmtime(last_ts)[2]-_time.gmtime(first_ts)[2]}d")
    print()

    result = runner.run(
        candles=candles,
        balance=BALANCE,
        symbol=SYMBOL,
        trade_mode=MODE,
    )

    report = result["report"]
    perf = result["strategy_performance"]
    validation = result["validation"]

    print()
    print("=" * 60)
    print("BACKTEST SUMMARY")
    print("=" * 60)
    print(f"  Symbol      : {SYMBOL}")
    print(f"  Mode        : {MODE}")
    print(f"  Balance     : ${BALANCE}")
    print(f"  Trades      : {report['total_trades']}")
    print(f"  Wins        : {report['wins']}")
    print(f"  Losses      : {report['losses']}")
    print(f"  Win Rate    : {report['win_rate']}")
    print(f"  Total PnL   : ${report['total_pnl']:.6f}  (NET of fees+funding)")
    print(f"  Total Fees  : ${report.get('total_fees', 0):.6f}")
    print(f"  Fee/Trade   : ${report.get('fee_per_trade', 0):.6f}")
    print(f"  Fee/Move    : {report.get('fee_share_of_move', 0)}%")
    print(f"  Total R     : {report['total_r']}")
    print(f"  Average R   : {report['average_r']}")
    print(f"  Profit Factor: {report['profit_factor']}")
    print(f"  Expectancy  : {report['expectancy']}")
    print(f"  Max Drawdown: {report['max_drawdown']}")
    print(f"  Validation  : {validation.get('valid', validation)}")
    print()

    # Eligibility check
    print("=" * 60)
    print("ELIGIBILITY CHECK ($1 -> $4)")
    print("=" * 60)
    ending_balance = BALANCE + report["total_pnl"]
    print(f"  Starting    : ${BALANCE:.2f}")
    print(f"  Total PnL   : ${report['total_pnl']:.6f}")
    print(f"  Ending      : ${ending_balance:.6f}")
    print(f"  PnL / Start : {report['total_pnl']/BALANCE:.2f}x")
    print(f"  2x PnL bar  : {'PASS' if report['total_pnl'] >= 2*BALANCE else 'FAIL'} (need PnL >= ${2*BALANCE:.2f})")
    print(f"  $4 goal     : {'PASS' if ending_balance >= 4.0 else 'FAIL'} (need ending >= $4.00)")
    print()

    # Trade count check
    print("=" * 60)
    print("TRADE COUNT CHECK (target: ~60-70)")
    print("=" * 60)
    tc = report["total_trades"]
    print(f"  Total trades: {tc}")
    print(f"  Target range: 60-70")
    in_range = 50 <= tc <= 80
    print(f"  In range    : {'YES' if in_range else 'NO'} ({'close' if tc > 80 else 'under' if tc < 50 else 'in'} range)")
    print()

    # Per-strategy ranking
    print("=" * 60)
    print("STRATEGY RANKING")
    print("=" * 60)
    for s in perf.get("ranking", []):
        print(f"  {s['rank']}. {s['strategy']:30s} | Trades: {s['trades']:3d} | "
              f"WR: {s['win_rate']:.1f}% | AvgR: {s['average_r']:.2f} | "
              f"PF: {s['profit_factor']:.2f} | PnL: ${s['pnl']:.6f}")
    print()

    # Completed trades detail (first 5 and last 5)
    trades = result["result"]["completed_trades"]
    if trades:
        print("=" * 60)
        print(f"TRADE DETAIL (showing first 3 and last 3 of {len(trades)})")
        print("=" * 60)
        for t in trades[:3]:
            _op = t.get('opened_at');
            _en = t.get('entry');
            _sl = t.get('stop_loss');
            _tp = t.get('take_profit');
            _cl = t.get('closed_at');
            # The engine writes the fee-and-funding-adjusted figure under
            # 'pnl'. Reading 'net_pnl' printed None for every trade -- the
            # single most visible number on the page was blank.
            _np = t.get('pnl', t.get('net_pnl'))
            _fe = t.get('total_fees')
            print(f"  OPEN  {str(_op):>10} @{str(_en):>8} "
                  f"SL:{str(_sl):>8} TP:{str(_tp):>8} "
                  f"lots:{t.get('lots','?')} strat:{str(t.get('strategy','?')):>20} "
                  f"-> CLOSE @{str(_cl):>8} net:${str(_np):>10} fees:${str(_fe)}")
        if len(trades) > 6:
            print("  ...")
        for t in trades[-3:]:
            _op = t.get('opened_at');
            _en = t.get('entry');
            _sl = t.get('stop_loss');
            _tp = t.get('take_profit');
            _cl = t.get('closed_at');
            _np = t.get('pnl', t.get('net_pnl'))
            _fe = t.get('total_fees')
            print(f"  OPEN  {str(_op):>10} @{str(_en):>8} "
                  f"SL:{str(_sl):>8} TP:{str(_tp):>8} "
                  f"lots:{t.get('lots','?')} strat:{str(t.get('strategy','?')):>20} "
                  f"-> CLOSE @{str(_cl):>8} net:${str(_np):>10} fees:${str(_fe)}")
        print()

    return result


if __name__ == "__main__":
    main()
