"""XRPUSD — compounding account simulation from a small balance (2026-11-04).

Every other harness in this repo answers "does the signal have edge" or
"what would a FIXED balance do". This one asks the question the operator
actually has: **starting from $1, does the account survive and grow?**

That is a different measurement, because the position size is a function
of the balance that the previous trade left behind. A 1.20% stop on 10
lots of ~$1.25 XRP is ~$0.15 of risk -- 15% of a $1 account -- so the
sequence of wins and losses decides whether there is an account at all.
A +45% average and a 6-loss streak that liquidates it are both true at
once, and only the second one matters.

Model, deliberately the operator's own rules:

    notional  = lots x 1 XRP x entry price
    lots      = 10 while balance < $5, 40 at/above $5, capped by what the
                balance can actually carry at max leverage
    fee       = notional x 0.04%   (maker entry AND maker exit)
    pnl       = notional x price move - fee
    ruin      = balance cannot fund one lot, or a trade takes it <= 0

Reports the sequential path, then a bootstrap over the SAME trade
population to estimate how much of the outcome is luck of ordering
(ruin probability, drawdown distribution, time to a target).

    python tools/xrp_compounding_sim.py <resolution> <days> [offset]
"""

import os
import sys
import random
from datetime import timezone, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from filters.xrp_swing.admission import (  # noqa: E402
    LOT_SIZE,
    MAKER_ROUND_TRIP,
    MAX_LEVERAGE,
    lots_for_balance,
    max_affordable_lots,
)
from market_data.candle_service import CandleService  # noqa: E402
from app.services.analysis_service import AnalysisService  # noqa: E402

RESOLUTION = (sys.argv[1] if len(sys.argv) > 1 else "1h").strip()
DAYS = int(sys.argv[2]) if len(sys.argv) > 2 else 400
OFFSET = int(sys.argv[3]) if len(sys.argv) > 3 else 0

SYMBOL = "XRPUSD"
MODE = "SWING"
START = 1.0
TARGETS = (5.0, 10.0, 25.0, 100.0)

# =====================================================================
# Scope: this book, nothing else.
# =====================================================================
os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join(
    ["Swing VWAP Reversion", "Swing Range Reversion"]
)
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.2"
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_BACKTEST_EXIT_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"
for _name, _default in (
    ("AEGIS_REVERSION_CONFIRM_BARS", "2"),
    ("AEGIS_REVERSION_MIN_SCORE", "45"),
    ("AEGIS_SWING_GOOD_CONF", "60"),
    ("AEGIS_SWING_CONV_CONF", "70"),
    ("AEGIS_SWING_INST_CONF", "85"),
    ("AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING", "60"),
):
    os.environ.setdefault(_name, _default)


def money(x):
    return f"${x:,.4f}"


def _cache_path():
    """Where this run's trade population is memoised, if asked."""

    path = os.environ.get("AEGIS_SIM_CACHE", "").strip()
    return path or None


def load_trades():
    """Return (trade rows, span) for the window.

    The backtest is the expensive half of this tool (minutes) while the
    sizing sweep is the cheap half (milliseconds). Memoising the trade
    rows lets one backtest answer every sizing question, which is the
    only fair way to compare them anyway -- same trades, same order,
    only the position size differs.
    """

    cache = _cache_path()
    if cache and os.path.exists(cache) and "--refresh" not in sys.argv:
        import json

        with open(cache, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        print(f"trades: CACHED from {cache}")
        return payload["trades"], (
            int(payload["span"][0]),
            int(payload["span"][1]),
        )

    candles = CandleService().load(symbol=SYMBOL, resolution=RESOLUTION)
    if not candles:
        return [], None
    end = int(candles[-1]["time"]) - OFFSET * 24 * 3600
    cutoff = end - DAYS * 24 * 3600
    window = [c for c in candles if cutoff <= int(c["time"]) <= end]
    if not window:
        return [], None

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model_for_leg(symbol=SYMBOL, mode=MODE),
        exit_policy=ExitPolicy.binary(),
    )
    result = runner.run(
        candles=window, balance=START, symbol=SYMBOL, trade_mode=MODE
    )
    report = result.get("report") or {}
    trades = report.get("trade_summaries") or []
    span = (int(window[0]["time"]), int(window[-1]["time"]))

    if cache:
        import json

        os.makedirs(os.path.dirname(cache) or ".", exist_ok=True)
        with open(cache, "w", encoding="utf-8") as handle:
            json.dump({"span": list(span), "trades": trades}, handle)
        print(f"trades: backtested, cached to {cache}")
    return trades, span


def to_returns(trades):
    """Per-trade price move, direction applied, as a fraction of entry."""

    out = []
    for trade in trades:
        entry = trade.get("entry")
        exit_price = trade.get("exit_price") or trade.get("exit")
        side = str(trade.get("side") or "").upper()
        if not entry or not exit_price or side not in ("BUY", "SELL"):
            continue
        entry = float(entry)
        exit_price = float(exit_price)
        direction = 1.0 if side == "BUY" else -1.0
        out.append((direction * (exit_price - entry) / entry, entry))
    return out


def _risk_lots(balance, entry, risk_pct):
    """Lots that put `risk_pct` of the balance at the stop.

    The operator ladder sizes in LOTS (10 then 40). At $1 that is ~$12.50
    of notional against a 1.20% stop, i.e. ~15% of the account per loss,
    so five stops in a row take more than half of it. Risk-based sizing
    asks the question the other way round: how much am I willing to lose
    on this trade, and how many lots is that?
    """
    sl_pct = float(os.environ.get("AEGIS_XRP_SWING_SL_PCT") or 0.0120)
    risk_cash = balance * risk_pct
    per_lot_risk = entry * sl_pct * LOT_SIZE
    if per_lot_risk <= 0:
        return 0
    return int(risk_cash / per_lot_risk)


def _parse_risk_pct(raw):
    """Read the sizing knob as a FRACTION, tolerating '5' or '5%'.

    Passing 5 meaning 500% silently pins every trade to the margin cap,
    which looks like a valid result and is not one -- so a value above 1
    is read as percent.
    """

    raw = (raw or "").strip().rstrip("%")
    if not raw:
        return None
    value = float(raw)
    if value > 1.0:
        value /= 100.0
    return value


def simulate(returns, start=START):
    """Sequential compounding. Returns (stats dict)."""

    risk_pct = _parse_risk_pct(os.environ.get("AEGIS_SIM_RISK_PCT"))

    balance = start
    peak = start
    max_dd = 0.0
    streak = 0
    worst_streak = 0
    hits = {t: None for t in TARGETS}
    trades = 0
    ruined_at = None
    fees = 0.0
    gross = 0.0

    for i, (ret, entry) in enumerate(returns):
        if risk_pct is None:
            lots = lots_for_balance(balance)
        else:
            lots = _risk_lots(balance, entry, risk_pct)
        affordable = max_affordable_lots(balance, entry, MAX_LEVERAGE, 0.25)
        lots = min(lots, max(affordable, 0))
        if lots <= 0:
            ruined_at = i
            break

        notional = lots * LOT_SIZE * entry
        fee = notional * MAKER_ROUND_TRIP
        pnl = notional * ret - fee
        balance += pnl
        gross += notional * ret
        fees += fee
        trades += 1

        if balance <= 0:
            balance = 0.0
            ruined_at = i
            break

        peak = max(peak, balance)
        if peak > 0:
            max_dd = max(max_dd, (peak - balance) / peak)
        streak = streak + 1 if pnl <= 0 else 0
        worst_streak = max(worst_streak, streak)
        for t in TARGETS:
            if hits[t] is None and balance >= t:
                hits[t] = trades

    return {
        "balance": balance,
        "trades": trades,
        "max_dd": max_dd,
        "worst_streak": worst_streak,
        "ruined_at": ruined_at,
        "fees": fees,
        "gross": gross,
        "hits": hits,
    }


def bootstrap(returns, trials=4000, horizon=200, seed=7):
    """Resample the trade population to separate edge from ordering."""

    rng = random.Random(seed)
    finals = []
    ruins = 0
    dds = []
    reach5 = 0
    for _ in range(trials):
        sample = [rng.choice(returns) for _ in range(min(horizon, len(returns) * 2))]
        stats = simulate(sample)
        finals.append(stats["balance"])
        dds.append(stats["max_dd"])
        if stats["ruined_at"] is not None:
            ruins += 1
        if stats["hits"][5.0] is not None:
            reach5 += 1
    finals.sort()
    dds.sort()
    n = len(finals)
    return {
        "ruin_rate": ruins / n,
        "reach5_rate": reach5 / n,
        "median_final": finals[n // 2],
        "p10_final": finals[int(n * 0.10)],
        "p90_final": finals[int(n * 0.90)],
        "median_dd": dds[n // 2],
        "p90_dd": dds[int(n * 0.90)],
    }


def main():
    trades, span = load_trades()
    if not trades:
        print("NO TRADES -- check the window and the env config")
        return 1
    returns = to_returns(trades)
    if not returns:
        print("no usable trade rows")
        return 1

    f = lambda t: datetime.fromtimestamp(int(t), timezone.utc).strftime(
        "%Y-%m-%d"
    )
    sizing = _parse_risk_pct(os.environ.get("AEGIS_SIM_RISK_PCT"))
    sizing = (
        f"risk {100.0 * sizing:.2f}% of balance per trade"
        if sizing
        else "operator ladder (10 lots < $5, 40 after)"
    )
    print(
        f"==== {SYMBOL} {MODE} {RESOLUTION} {DAYS}d offset {OFFSET} ===="
    )
    print(f"sizing: {sizing}")
    print(f"window {f(span[0])} -> {f(span[1])}   start balance {money(START)}")
    print(f"trades in window: {len(returns)}")

    wins = sum(1 for r, _ in returns if r > 0)
    print(f"price-move winrate: {100.0 * wins / len(returns):.2f}%")

    stats = simulate(returns)
    print()
    print("--- SEQUENTIAL COMPOUNDING (this exact order) ---")
    print(f"trades taken        : {stats['trades']}")
    print(f"final balance       : {money(stats['balance'])}")
    print(f"multiple of start   : {stats['balance'] / START:.2f}x")
    print(f"max drawdown        : {100.0 * stats['max_dd']:.1f}%")
    print(f"worst losing streak : {stats['worst_streak']}")
    print(f"ruined              : {'YES at trade ' + str(stats['ruined_at']) if stats['ruined_at'] is not None else 'no'}")
    share = 100.0 * stats["fees"] / stats["gross"] if stats["gross"] > 0 else float("inf")
    print(f"fee share of gross  : {share:.2f}%")
    for t in TARGETS:
        hit = stats["hits"][t]
        print(f"trades to reach ${t:g} : {hit if hit is not None else 'not reached'}")

    boot = bootstrap(returns)
    print()
    print("--- BOOTSTRAP (same trades, resampled order; 200-trade horizons) ---")
    print(f"ruin rate           : {100.0 * boot['ruin_rate']:.2f}%")
    print(f"reach $5 rate       : {100.0 * boot['reach5_rate']:.2f}%")
    print(f"median final        : {money(boot['median_final'])}")
    print(f"10th percentile     : {money(boot['p10_final'])}")
    print(f"90th percentile     : {money(boot['p90_final'])}")
    print(f"median max drawdown : {100.0 * boot['median_dd']:.1f}%")
    print(f"90th pct drawdown   : {100.0 * boot['p90_dd']:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
