"""
AEGIS Backtest Launcher
"""

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService


def run_backtest(symbol, mode):

    print()
    print("========================================")
    print(f"BACKTEST: {symbol} | {mode}")
    print("========================================")

    analysis = AnalysisService()

    runner = BacktestRunner(
        analysis
    )

    candle_service = CandleService()

    balance = 100

    candles = candle_service.load(
        symbol=symbol,
        resolution="1m",
    )

    print(
        "Loaded candles:",
        len(candles),
    )

    if not candles:

        print(
            "NO SAVED CANDLES FOUND"
        )

        return

    result = runner.run(
        candles=candles,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    print()

    completed_trades = result[
        "result"
    ][
        "completed_trades"
    ]

    print(
        "Completed trades:",
        len(completed_trades),
    )

    print(
        "Validation:",
        result["validation"],
    )

    report = result["report"]

    performance = result[
        "strategy_performance"
    ]

    print()

    print(
        "========== BACKTEST SUMMARY =========="
    )

    print(
        "Symbol        :",
        symbol,
    )

    print(
        "Mode          :",
        mode,
    )

    print(
        "Trades        :",
        report["total_trades"],
    )

    print(
        "Wins          :",
        report["wins"],
    )

    print(
        "Losses        :",
        report["losses"],
    )

    print(
        "Win Rate      :",
        report["win_rate"],
    )

    print(
        "Total PnL     :",
        report["total_pnl"],
    )

    print(
        "Total R       :",
        report["total_r"],
    )

    print(
        "Average R     :",
        report["average_r"],
    )

    print(
        "Profit Factor :",
        report["profit_factor"],
    )

    print(
        "Expectancy    :",
        report["expectancy"],
    )

    print(
        "Max Drawdown  :",
        report["max_drawdown"],
    )

    print(
        "Validation    :",
        result["validation"]["valid"],
    )

    print()

    print(
        "Strategy Ranking:"
    )

    for strategy in performance[
        "ranking"
    ]:

        print(
            strategy["rank"],
            "|",
            strategy["strategy"],
            "| Trades:",
            strategy["trades"],
            "| Win Rate:",
            strategy["win_rate"],
            "| Avg R:",
            strategy["average_r"],
            "| PF:",
            strategy["profit_factor"],
            "| PnL:",
            strategy["pnl"],
        )

    print(
        "======================================"
    )


def main():

    print()
    print("========================================")
    print("          AEGIS BACKTEST")
    print("========================================")
    print()
    print("1. BTCUSD")
    print("2. ETHUSD")
    print("3. BTCUSD + ETHUSD")
    print()

    choice = input(
        "Select backtest: "
    ).strip()

    if choice == "1":

        symbols = [
            "BTCUSD",
        ]

    elif choice == "2":

        symbols = [
            "ETHUSD",
        ]

    elif choice == "3":

        symbols = [
            "BTCUSD",
            "ETHUSD",
        ]

    else:

        print(
            "Invalid selection."
        )

        return

    print()
    print("Select mode:")
    print()
    print("1. SCALP")
    print("2. SWING")
    print("3. SCALP + SWING")
    print()

    mode_choice = input(
        "Select mode: "
    ).strip()

    if mode_choice == "1":

        modes = [
            "SCALP",
        ]

    elif mode_choice == "2":

        modes = [
            "SWING",
        ]

    elif mode_choice == "3":

        modes = [
            "SCALP",
            "SWING",
        ]

    else:

        print(
            "Invalid mode."
        )

        return

    for symbol in symbols:

        for mode in modes:

            run_backtest(
                symbol,
                mode,
            )

    print()

    print(
        "========================================"
    )

    print(
        "BACKTEST RUN COMPLETE"
    )

    print(
        "========================================"
    )


if __name__ == "__main__":

    main()