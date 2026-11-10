"""XRPUSD -- is "$1 -> $2 in a week" viable, or is it a coin flip? (2026-11-04)

The measured book (400 days, 106 trades) wins 81.13% of the time at a
0.40% target against a 1.20% stop. That is a real edge of +0.0578% of
notional per trade after 0.04% fees. This tool asks the only question
that matters for a $1 account asked to double inside seven days:

    what leverage does doubling need, and what does that leverage do to
    the survival probability?

The answer is arithmetic, not opinion, so nothing here is tuned:

  * per trade, at leverage L (notional / balance), a win moves the
    balance by L*(TP - cost) and a loss by L*(SL + cost), where cost is
    the round trip fee plus the spread actually crossed;
  * a single loss at or beyond -100% is ruin, not a drawdown -- on a $1
    account there is no cushion to absorb it;
  * therefore the leverage that makes doubling fast is exactly the
    leverage that makes one losing trade terminal, and the book loses
    ~19% of the time.

Run:
    python tools/xrp_week_double.py
    python tools/xrp_week_double.py data/reports/xrp_trades_1h_400.json
"""

import json
import os
import random
import sys
from statistics import median

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TP = float(os.environ.get("AEGIS_XRP_SWING_TP_PCT") or 0.0040)
SL = float(os.environ.get("AEGIS_XRP_SWING_SL_PCT") or 0.0120)
FEE_ROUND_TRIP = 0.0004          # maker/maker, both legs
# Maker orders do not cross the spread, but a stop that fills is a taker
# order at a bad moment. One tick each way on XRP is ~0.0125% of price;
# assume one tick, not two, so the estimate stays generous.
SPREAD_COST = 0.000125
COST = FEE_ROUND_TRIP + SPREAD_COST

START = 1.0
GOAL = 2.0
TRIALS = 20000
DEFAULT_WINRATE = 0.8113

# Trades per week each timeframe can physically supply with one position
# at a time and a multi-bar hold. These are ceilings, not strategy
# output: a strategy that fires more often is re-entering the same move.
TRADES_PER_WEEK = {
    "1h": 1.9,
    "15m": 5.5,
    "5m": 16.5,
    "1m": 80.0,
}

LEVERAGES = (1, 2, 5, 10, 20, 40, 60, 80)


def load_winrate(path):
    if not path or not os.path.exists(path):
        return DEFAULT_WINRATE, None
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    trades = payload.get("trades") or []
    wins = 0
    counted = 0
    for trade in trades:
        entry = trade.get("entry")
        exit_price = trade.get("exit_price") or trade.get("exit")
        side = str(trade.get("side") or "").upper()
        if not entry or not exit_price or side not in ("BUY", "SELL"):
            continue
        direction = 1.0 if side == "BUY" else -1.0
        move = direction * (float(exit_price) - float(entry)) / float(entry)
        counted += 1
        if move > 0:
            wins += 1
    if not counted:
        return DEFAULT_WINRATE, None
    return wins / counted, counted


def week_outcome(leverage, winrate, trades, rng):
    """One simulated week. Returns (final_balance, ruined, hit_goal)."""

    win_move = leverage * (TP - COST)
    loss_move = leverage * (SL + COST)

    balance = START
    for _ in range(int(trades)):
        if rng.random() < winrate:
            balance *= 1.0 + win_move
        else:
            balance *= 1.0 - loss_move
        if balance <= 0.0:
            return 0.0, True, False
        if balance >= GOAL:
            return balance, False, True
    return balance, False, False


def monte_carlo(leverage, winrate, trades, seed=7):
    rng = random.Random(seed)
    finals = []
    hits = 0
    ruins = 0
    for _ in range(TRIALS):
        balance, ruined, hit = week_outcome(leverage, winrate, trades, rng)
        finals.append(balance)
        ruins += 1 if ruined else 0
        hits += 1 if hit else 0
    return {
        "hit": hits / TRIALS,
        "ruin": ruins / TRIALS,
        "median": median(finals),
        "win_move": leverage * (TP - COST),
        "loss_move": leverage * (SL + COST),
    }


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/reports/xrp_trades_1h_400.json"
    winrate, counted = load_winrate(path)

    print("==== CAN $1 BECOME $2 IN SEVEN DAYS? XRPUSD ====")
    print(f"trade population : {path}" + (f" ({counted} trades)" if counted else ""))
    print(f"measured winrate : {100 * winrate:.2f}%")
    print(f"target / stop    : {100 * TP:.2f}% / {100 * SL:.2f}%")
    print(
        "cost per trade   : "
        f"{100 * COST:.4f}% of notional "
        f"(fee {100 * FEE_ROUND_TRIP:.4f}% + spread {100 * SPREAD_COST:.4f}%)"
    )
    breakeven_wr = (SL + COST) / (SL + TP)
    print(f"breakeven winrate: {100 * breakeven_wr:.2f}%")
    print(f"winrate margin   : {100 * (winrate - breakeven_wr):+.2f} pp")

    print()
    print("--- THE ARITHMETIC: WHAT DOUBLING REQUIRES ---")
    print(
        f"{'leverage':>9}{'win move':>11}{'loss move':>11}"
        f"{'wins to 2x':>12}{'one loss is':>14}"
    )
    for leverage in LEVERAGES:
        win_move = leverage * (TP - COST)
        loss_move = leverage * (SL + COST)
        if win_move <= 0:
            wins_needed = "never"
        else:
            growth = 1.0 + win_move
            wins_needed = "-"
            balance = 1.0
            for count in range(1, 500):
                balance *= growth
                if balance >= GOAL:
                    wins_needed = str(count)
                    break
        verdict = "ruin" if loss_move >= 1.0 else f"-{100 * loss_move:.0f}%"
        print(
            f"{leverage:>8}x{100 * win_move:>10.2f}%{100 * loss_move:>10.2f}%"
            f"{wins_needed:>12}{verdict:>14}"
        )

    print()
    print("--- ONE WEEK, %d simulated $1 accounts per row ---" % TRIALS)
    header = (
        f"{'tf':>5}{'trades/wk':>11}{'leverage':>10}"
        f"{'reached $2':>12}{'wiped out':>11}{'median':>9}"
    )
    print(header)
    print("-" * len(header))
    for label, trades in TRADES_PER_WEEK.items():
        for leverage in (10, 20, 40, 60, 80):
            result = monte_carlo(leverage, winrate, trades)
            print(
                f"{label:>5}{trades:>11.1f}{leverage:>9}x"
                f"{100 * result['hit']:>11.1f}%{100 * result['ruin']:>10.1f}%"
                f"{result['median']:>9.3f}"
            )

    print()
    print("--- HOW MANY WEEKS DOES DOUBLING ACTUALLY TAKE SAFELY? ---")
    # At the largest leverage that survives TWO consecutive losses, the
    # account still has a real (if small) chance of finishing the week.
    for leverage in (2, 5, 10, 20):
        loss_move = leverage * (SL + COST)
        balance = 1.0
        for week in range(1, 4001):
            balance *= (1.0 + leverage * (TP - COST)) ** TRADES_PER_WEEK["1h"]
            if balance >= GOAL:
                print(
                    f"  {leverage:>2}x (one loss -{100 * loss_move:>5.1f}%): "
                    f"{week} weeks to double, all-win assumption"
                )
                break
        else:
            print(f"  {leverage:>2}x: does not double in 4000 weeks")

    print()
    print("NOTE: the all-win column is a floor on the time, not a forecast.")
    print("The simulated rows are the honest ones: at the leverage that")
    print("doubles in a week, one losing trade ends the account, and this")
    print("book loses ~19% of the time.")


if __name__ == "__main__":
    main()
