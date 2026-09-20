"""
Human-readable sections shared by the backtest launcher scripts.

Design: the full report must stay readable at any sample size. Per-trade
rows are the least information-dense output, so the ledger is capped at
the most recent trades; everything aggregate (ranking, side splits,
strategy details) always prints in full. Every per-trade row carries the
entry market factors (regime, RSI/ATR/EMA/MACD, confidence, risk score)
so the output doubles as the AI-learning feature record.
"""

MINIMUM_STRATEGY_TRADES = 30
MAX_LEDGER_ROWS = 40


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
