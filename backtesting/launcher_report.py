"""
Human-readable sections shared by the backtest launcher scripts.

Design: the full report must stay readable at any sample size. Per-trade
rows are the least information-dense output, so the ledger is capped at
the most recent trades; everything aggregate (ranking, side splits,
strategy details) always prints in full. Every per-trade row carries the
entry market factors (regime, RSI/ATR/EMA/MACD, confidence, risk score)
so the output doubles as the AI-learning feature record.
"""

from backtesting.baselines import compute_baselines
from backtesting.bootstrap import MIN_TRADES, bootstrap_expectancy

MINIMUM_STRATEGY_TRADES = 30
MAX_LEDGER_ROWS = 40

# Baseline window: the same bounded tail the engine decision loop sees
# (backtest_engine LOOKBACK_CANDLES). Computing baselines over the whole
# archive would answer a different question than the strategy ran.
BASELINE_WINDOW_CANDLES = 1500
RESEARCH_BASELINE_SEED = 0


def _value(value, default="--"):
    return default if value is None else value


def _factor(factors, key):
    if not isinstance(factors, dict):
        return "--"
    value = factors.get(key)
    if value is None:
        return "--"
    if isinstance(value, float):
        return f"{value:.2f}"
    return value


def print_strategy_report(result) -> None:
    """Print strategy ranking (with long/short splits) and a capped,
    factor-rich trade ledger."""
    report = result.get("report", {})
    performance = result.get("strategy_performance", {})
    ranking = performance.get("ranking", [])

    print()
    print("========== COST HEADLINE (net, not gross) ==========")
    print(
        f'gross {report.get("gross_pnl", 0):.4f} | '
        f'fees {report.get("total_fees", 0):.4f} | '
        f'net {report.get("total_pnl", report.get("net_pnl", 0)):.4f} | '
        f'turnover {report.get("turnover", 0)}x | '
        f'fee/trade {report.get("fee_per_trade", 0):.4f} | '
        f'fee/move {report.get("fee_share_of_move", 0)}%'
    )
    if (report.get("turnover", 0) or 0) > 20 or (
        report.get("fee_share_of_move", 0) or 0
    ) > 50:
        print("FLAG: churn or fee-wall — turnover>20x or fee/move>50%")

    print()
    print("========== STRATEGY RANKING ==========")
    if not ranking:
        print("No completed trades were available for strategy ranking.")
    else:
        print(
            "Rank | Strategy | Trades | Win Rate | PnL | Average R | "
            "Profit Factor"
        )
        for item in ranking:
            print(
                f'{item.get("rank", "--")} | '
                f'{item.get("strategy", "UNKNOWN")} | '
                f'{item.get("trades", 0)} | '
                f'{item.get("win_rate", 0)}% | '
                f'{item.get("pnl", 0)} | '
                f'{item.get("average_r", 0)} | '
                f'{item.get("profit_factor", 0)}'
            )

    print()
    print("========== STRATEGY DETAILS (LONG / SHORT) ==========")
    strategy_stats = report.get("strategy_stats", {})
    if not strategy_stats:
        print("No completed strategy trades were available.")
    else:
        print(
            "Strategy | Trades | Status | Long (n / PnL / WR) | "
            "Short (n / PnL / WR) | Net PnL | Avg R | PF"
        )
        for strategy, stats in strategy_stats.items():
            trades = stats.get("trades", 0)
            if trades < MINIMUM_STRATEGY_TRADES:
                status = "INSUFFICIENT SAMPLE"
            elif stats.get("pnl", 0) > 0 and stats.get("profit_factor", 0) > 1:
                status = "PROFITABLE SAMPLE"
            else:
                status = "LOSING SAMPLE"
            long_part = (
                f'{stats.get("long_trades", 0)} / '
                f'{stats.get("long_pnl", 0)} / '
                f'{stats.get("long_win_rate", 0)}%'
            )
            short_part = (
                f'{stats.get("short_trades", 0)} / '
                f'{stats.get("short_pnl", 0)} / '
                f'{stats.get("short_win_rate", 0)}%'
            )
            print(
                f"{strategy} | {trades} | {status} | "
                f"{long_part} | {short_part} | "
                f"{stats.get('pnl', 0):.4f} | "
                f"{stats.get('average_r', 0):.4f} | "
                f"{stats.get('profit_factor', 0)}"
            )

    print(
        f"Validation requires at least {MINIMUM_STRATEGY_TRADES} "
        "completed trades per strategy; status is not a profitability claim."
    )

    # ---------------------------------------------------------
    # Trade ledger — capped, factor-rich
    # ---------------------------------------------------------

    trades = report.get("trade_summaries", [])
    if not trades:
        print()
        print("========== TRADE LEDGER ==========")
        print("No completed trades were recorded.")
        return

    print()
    print("========== TRADE LEDGER ==========")
    print(
        "Trade | Strategy | Side | Regime | Entry | Exit | PnL | R | "
        "Reason | Dur(min) | RSI | ATR | EMA20/50 | Conf | Risk"
    )
    for trade in trades[-MAX_LEDGER_ROWS:]:
        factors = trade.get("entry_factors") or {}
        ema = f'{_factor(factors, "ema20")}/{_factor(factors, "ema50")}'
        print(
            f'{_value(trade.get("trade_number"))} | '
            f'{_value(trade.get("strategy"), "UNKNOWN")} | '
            f'{_value(trade.get("side"))} | '
            f'{_value(trade.get("regime"))} | '
            f'{_value(trade.get("entry"))} | '
            f'{_value(trade.get("exit"))} | '
            f'{_value(trade.get("pnl"))} | '
            f'{_value(trade.get("r_multiple"))} | '
            f'{_value(trade.get("exit_reason"))} | '
            f'{_value(trade.get("duration_minutes"))} | '
            f'{_factor(factors, "rsi14")} | '
            f'{_factor(factors, "atr14")} | '
            f'{ema} | '
            f'{_factor(factors, "confidence")} | '
            f'{_factor(factors, "risk_score")}'
        )

    hidden = len(trades) - MAX_LEDGER_ROWS
    if hidden > 0:
        print(
            f"... {hidden} earlier trades omitted (ledger capped at "
            f"{MAX_LEDGER_ROWS}; full data stays in the run result / JSON "
            "export)."
        )


def print_research_report(result, candles, symbol) -> None:
    """Baselines + bootstrap CI for the SAME window the strategy ran.

    Research-only context: a strategy number without a yardstick is not
    interpretable. Prints five baselines computed on the same candle
    tail (last BASELINE_WINDOW_CANDLES), then the bootstrap CI for the
    strategy's own per-trade expectancy. Insufficiency is printed, not
    hidden. Never mutates `result` or changes execution. Returns
    {"baselines", "sensitivity", "bootstrap"} so save_run_export can
    persist all three in the run export (and the registry claim joins
    the BH family).
    """
    if not candles:
        print()
        print("========== BASELINES ==========")
        print("No candles loaded; baselines unavailable.")
        return None

    window = candles[-BASELINE_WINDOW_CANDLES:]
    print()
    print("========== BASELINES (same window, same cost model) ==========")
    print(
        f"window: last {len(window)} of {len(candles)} candles | "
        "strategy trades are NOT rebased to this window"
    )
    try:
        baselines = compute_baselines(window, symbol, seed=RESEARCH_BASELINE_SEED)
    except Exception as exc:  # research-only must never kill the launcher
        print(f"Baselines unavailable ({exc.__class__.__name__}: {exc})")
        baselines = None
    if baselines:
        for name, item in baselines.items():
            if not item.get("sufficient"):
                print(f"{name:<14} -- ({item.get('note', 'insufficient')})")
                continue
            wr = item.get("win_rate")
            wr_part = f" | WR {wr}%" if wr is not None else ""
            print(
                f"{name:<14} pnl {item.get('pnl', 0):.4f} | "
                f"trades {item.get('trades', 0)}{wr_part}"
            )

    # Parameter sensitivity map: vectorbt-style fast kernel (numba when
    # available), equivalence-tested against the reference engine —
    # same cells, same cost model, same report shape. Research-only;
    # failures never kill the launcher.
    sensitivity = None
    try:
        from backtesting.fast_sweep import fast_sensitivity_map
        from backtesting.sensitivity import print_sensitivity

        sensitivity = fast_sensitivity_map(window, symbol, lots=1)
        print_sensitivity(sensitivity)
    except Exception as exc:  # research-only must never kill the launcher
        print(f"Sensitivity map unavailable ({exc.__class__.__name__}: {exc})")

    trade_summaries = (result.get("report") or {}).get("trade_summaries") or []
    if not trade_summaries:
        print(
            "Bootstrap expectancy: no completed strategy trades in this run."
        )
        return {
            "baselines": baselines,
            "sensitivity": sensitivity,
            "bootstrap": None,
        }
    ci = bootstrap_expectancy(trade_summaries)
    print()
    print("========== STRATEGY EXPECTANCY (bootstrap 95% CI) ==========")
    if not ci.get("sufficient"):
        print(
            f"INSUFFICIENT: {ci.get('trades', 0)} trades "
            f"(< {MIN_TRADES}); point estimate {ci.get('expectancy', 0):.4f} "
            "but no honest CI at this size."
        )
        return {"baselines": baselines, "sensitivity": sensitivity, "bootstrap": ci}
    print(
        f"expectancy {ci['expectancy']:.4f} | "
        f"95% CI [{ci['ci_lower']:.4f}, {ci['ci_upper']:.4f}] | "
        f"P(exp <= 0) = {ci['prob_expectancy_leq_zero']}"
    )
    if ci["ci_lower"] > 0:
        print("CI clears zero: edge is distinguishable from fee drag ON THIS SAMPLE.")
    elif ci["ci_upper"] <= 0:
        print("CI is entirely <= 0: the sample shows no positive edge.")
    else:
        print("CI straddles zero: more evidence needed before trusting this edge.")
    return {"baselines": baselines, "sensitivity": sensitivity, "bootstrap": ci}
