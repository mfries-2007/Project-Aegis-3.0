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

    # Survival + fee-wall context (net-of-fees trade series):
    # max drawdown from the stored equity curve, and break-even win
    # rate 1/(1+b) from the realized payoff ratio b = avg win / avg
    # loss. "You ran 29% WR; your payoff ratio needed 34%" is the fee
    # wall in one sentence.
    trades = report.get("trade_summaries", [])
    print(
        f'max_drawdown {report.get("max_drawdown", 0):.4f} '
        f'({len(trades)} trades)'
    )
    wins = [t.get("pnl", 0) for t in trades if t.get("pnl", 0) > 0]
    losses = [abs(t.get("pnl", 0)) for t in trades if t.get("pnl", 0) < 0]
    if wins and losses:
        payoff = (sum(wins) / len(wins)) / (sum(losses) / len(losses))
        realized_wr = 100.0 * len(wins) / len(trades)
        print(
            f"break-even WR {100.0 / (1.0 + payoff):.1f}% at realized "
            f"payoff b={payoff:.2f} — actual WR {realized_wr:.1f}% "
            f"({'above' if realized_wr > 100.0 / (1.0 + payoff) else 'BELOW'} "
            "break-even)"
        )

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


def _regime_adjusted_expectancy(baselines, ci):
    """Sharpe 1964 applied: alpha/trade = strategy expectancy net of what
    the market window itself gave. Buy-and-hold pnl is amortized over the
    strategy's own trade count, so both numbers are per-trade and the
    difference answers "did the signal add anything the window didn't?".
    Insufficiency propagates: no honest BH, no honest alpha.
    """
    if not (isinstance(baselines, dict) and isinstance(ci, dict)):
        return None
    bh = baselines.get("buy_and_hold") or {}
    if not bh.get("sufficient"):
        return None
    bh_pnl = bh.get("pnl")
    expectancy = ci.get("expectancy")
    if not isinstance(bh_pnl, (int, float)) or not isinstance(
        expectancy, (int, float)
    ):
        return None
    trades = ci.get("trades") or 0
    if trades <= 0:
        return None
    alpha = expectancy - bh_pnl / trades
    return {
        "alpha_per_trade": round(alpha, 6),
        "bh_per_trade": round(bh_pnl / trades, 6),
        "strategy_expectancy": round(expectancy, 6),
        "strategy_trades": trades,
    }


def print_research_report(result, candles, symbol) -> None:
    """Baselines + regime-adjusted expectancy + bootstrap CI for the SAME
    window the strategy ran.

    Research-only context: a strategy number without a yardstick is not
    interpretable. Prints the baselines computed on the same candle tail
    (last BASELINE_WINDOW_CANDLES), the strategy's alpha/trade vs
    buy-and-hold on the same window (a bull-window strategy's expectancy
    stops looking like skill), then the bootstrap CI for the strategy's
    own per-trade expectancy. Insufficiency is printed, not hidden.
    Never mutates `result` or changes execution. Returns
    {"baselines", "sensitivity", "bootstrap", "regime_adjusted"} so
    save_run_export can persist all four in the run export (and the
    registry claim joins the BH family).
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
            "regime_adjusted": None,
        }
    ci = bootstrap_expectancy(trade_summaries)

    # Sharpe 1964: expectancy net of the window's own drift. Computed
    # from the insufficient CI too — a point estimate still carries the
    # alpha question even when n < MIN_TRADES.
    regime_adjusted = _regime_adjusted_expectancy(baselines, ci)

    print()
    print("========== STRATEGY EXPECTANCY (bootstrap 95% CI) ==========")
    if not ci.get("sufficient"):
        print(
            f"INSUFFICIENT: {ci.get('trades', 0)} trades "
            f"(< {MIN_TRADES}); point estimate {ci.get('expectancy', 0):.4f} "
            "but no honest CI at this size."
        )
        return {
            "baselines": baselines,
            "sensitivity": sensitivity,
            "bootstrap": ci,
            "regime_adjusted": regime_adjusted,
        }
    print(
        f"expectancy {ci['expectancy']:.4f} | "
        f"95% CI [{ci['ci_lower']:.4f}, {ci['ci_upper']:.4f}] | "
        f"P(exp <= 0) = {ci['prob_expectancy_leq_zero']}"
    )
    if regime_adjusted:
        print(
            f"alpha/trade {regime_adjusted['alpha_per_trade']:.4f} = "
            f"expectancy {regime_adjusted['strategy_expectancy']:.4f} "
            f"- B&H {regime_adjusted['bh_per_trade']:.4f} (amortized over "
            f"{regime_adjusted['strategy_trades']} trades)"
        )
        if regime_adjusted["alpha_per_trade"] > 0:
            print(
                "Alpha positive: the signal adds beyond the window's own "
                "drift ON THIS SAMPLE."
            )
        else:
            print(
                "Alpha non-positive: expectancy is the window's drift, not "
                "skill."
            )
    if ci["ci_lower"] > 0:
        print("CI clears zero: edge is distinguishable from fee drag ON THIS SAMPLE.")
    elif ci["ci_upper"] <= 0:
        print("CI is entirely <= 0: the sample shows no positive edge.")
    else:
        print("CI straddles zero: more evidence needed before trusting this edge.")
    return {
        "baselines": baselines,
        "sensitivity": sensitivity,
        "bootstrap": ci,
        "regime_adjusted": regime_adjusted,
    }
