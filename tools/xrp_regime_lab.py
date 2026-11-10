"""XRPUSD SWING — regime, timeframe and leverage lab (2026-11-03).

One tool, three questions, because they are the same measurement:

1. **Volatility regime.** Bucket every trade by the Bollinger bandwidth
   percentile at its ENTRY bar, and report winrate against that cell's
   own random-walk baseline (``SL/(TP+SL)``). ADX was doing this job
   before; band width is the dimension a reversion book actually cares
   about.
2. **Timeframe.** Run the same book on 15m, 1h and 4h. Mean reversion on
   an hourly bar is a different physical claim from mean reversion on a
   minute bar, and the earlier campaign never tested it above 15m.
3. **Leverage.** The 40x path (TP 0.40% / SL 1.20%) is the only
   geometry that can satisfy 75% winrate AND a 10% fee share, because at
   100x a 1.20% stop sits past the liquidation.

Why the geometry is passed in absolute percent
----------------------------------------------
The engine takes ``TP_R`` (target/stop) and ``STOP_ATR_MULT`` (stop as a
multiple of ATR, which differs by timeframe). This tool measures the
ATR of the window it loaded, converts your absolute percentages into
those two knobs, and reports the conversion, so a 0.40%/1.20% request
means 0.40%/1.20% on every timeframe instead of drifting with ATR.

    python tools/xrp_regime_lab.py <resolution> <days> <tp%> <sl%> <lev>

Examples
--------
    python tools/xrp_regime_lab.py 15m 60 0.40 1.20 40
    python tools/xrp_regime_lab.py 1h  300 0.40 1.20 40
    python tools/xrp_regime_lab.py 4h  600 0.40 1.20 40
"""

import os
import sys

RESOLUTION = sys.argv[1] if len(sys.argv) > 1 else "15m"
DAYS = float(sys.argv[2]) if len(sys.argv) > 2 else 60
TP_PCT = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0040
SL_PCT = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0120
LEVERAGE = float(sys.argv[5]) if len(sys.argv) > 5 else 40.0

# --- scope: two strategies, one symbol, one mode -----------------------
os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join([
    "Swing VWAP Reversion",
    "Swing Range Reversion",
])
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.2"
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_REVERSION_CONFIRM_BARS"] = "2"
os.environ["AEGIS_REVERSION_MIN_SCORE"] = "45"

# Verdict tiers: the strategies score 55-90.
os.environ["AEGIS_SWING_GOOD_CONF"] = "60"
os.environ["AEGIS_SWING_CONV_CONF"] = "70"
os.environ["AEGIS_SWING_INST_CONF"] = "85"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING"] = "60"

# Maker on BOTH legs, filled as maker.
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_BACKTEST_EXIT_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"

# Entry selection knobs (unchanged from the shipped book).
os.environ["AEGIS_XRP_SWING_MIN_STRETCH"] = "1.5"
os.environ["AEGIS_XRP_SWING_MAX_ADX"] = "25"
os.environ["AEGIS_XRP_SWING_RESOLUTION"] = RESOLUTION
os.environ["AEGIS_XRP_SWING_GUARD_LEVERAGE"] = str(LEVERAGE)

# The strategies run their own admission (fee share, liquidation distance)
# before they emit a signal, using AEGIS_XRP_SWING_TP_PCT / _SL_PCT. If
# those keep their shipped defaults (0.60%/1.60%) a 40x guard refuses the
# 1.60% stop and NOTHING is ever emitted -- the first run of this lab
# measured 0 trades for exactly that reason. Handing the strategies the
# same absolute geometry the engine is about to trade keeps admission and
# execution talking about the same trade.
os.environ["AEGIS_XRP_SWING_TP_PCT"] = str(TP_PCT)
os.environ["AEGIS_XRP_SWING_SL_PCT"] = str(SL_PCT)

# The regime gate is measured here, not imposed.
os.environ.pop("AEGIS_XRP_SWING_REGIMES", None)

sys.path.insert(0, ".")

from core.paths import DATA_DIR  # noqa: E402
from storage.database.trade_database import TradeDatabase  # noqa: E402

TradeDatabase.DB_PATH = DATA_DIR / "research" / "aegis_research.db"

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from filters.xrp_swing.admission import (  # noqa: E402
    LOT_SIZE,
    MAKER_ROUND_TRIP,
    lots_for_balance,
    max_affordable_lots,
)
from filters.xrp_swing.regime import (  # noqa: E402
    bandwidth_rank,
    classify,
)
from market_data.candle_service import CandleService  # noqa: E402

SYMBOL = "XRPUSD"
MODE = "SWING"
START_BALANCE = 1.0


def aggregate(candles, factor):
    """Roll smaller bars up into `factor`-bar buckets."""

    out = []
    for i in range(0, len(candles) - factor + 1, factor):
        chunk = candles[i:i + factor]
        out.append({
            "time": chunk[0]["time"],
            "open": chunk[0]["open"],
            "high": max(c["high"] for c in chunk),
            "low": min(c["low"] for c in chunk),
            "close": chunk[-1]["close"],
            "volume": sum(c.get("volume") or 0 for c in chunk),
        })
    return out


def load_candles():
    if RESOLUTION == "4h":
        base = CandleService().load(symbol=SYMBOL, resolution="1h")
        return aggregate(base, 4)
    if RESOLUTION == "2h":
        base = CandleService().load(symbol=SYMBOL, resolution="1h")
        return aggregate(base, 2)
    return CandleService().load(symbol=SYMBOL, resolution=RESOLUTION)


def entry_time(trade):
    raw = trade.get("opened_at") or trade.get("entry_time")
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip()
    if text.isdigit():
        return int(text)
    try:
        import datetime as dt

        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return int(parsed.timestamp())
    except ValueError:
        return None


def main():
    print(f"==== XRPUSD SWING lab — {RESOLUTION}, {DAYS:.0f}d, "
          f"TP {TP_PCT:.2%} / SL {SL_PCT:.2%} @ {LEVERAGE:.0f}x ====")

    candles = load_candles()
    if not candles:
        print("no candles")
        return
    end = candles[-1]["time"]
    window = [c for c in candles if c["time"] >= end - DAYS * 86400]
    print(f"bars={len(window)}  span={window[0]['time']}..{window[-1]['time']}")

    # ATR of this timeframe -> convert absolute geometry to engine knobs.
    ranges = [
        abs(c["high"] - c["low"]) / c["close"]
        for c in window[-500:]
        if c.get("close")
    ]
    atr_pct = sum(ranges) / len(ranges) if ranges else 0.0
    if atr_pct <= 0:
        print("cannot measure ATR")
        return
    stop_mult = SL_PCT / atr_pct
    tp_r = TP_PCT / SL_PCT

    print(f"ATR({RESOLUTION}) = {atr_pct:.4%} of price")
    print(f"-> AEGIS_SWING_STOP_ATR_MULT_XRPUSD={stop_mult:.3f}")
    print(f"-> AEGIS_SWING_TP_R_XRPUSD={tp_r:.3f}")
    print(f"baseline winrate = {SL_PCT/(TP_PCT+SL_PCT):.2%}   "
          f"fee share of target = {MAKER_ROUND_TRIP/TP_PCT:.2%}")
    print()

    os.environ["AEGIS_SWING_STOP_ATR_MULT_XRPUSD"] = f"{stop_mult:.4f}"
    os.environ["AEGIS_SWING_TP_R_XRPUSD"] = f"{tp_r:.4f}"

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model_for_leg(symbol=SYMBOL, mode=MODE),
        exit_policy=ExitPolicy.binary(),
    )
    result = runner.run(
        candles=window, balance=START_BALANCE, symbol=SYMBOL, trade_mode=MODE,
    )
    report = result.get("report") or {}
    trades = report.get("trade_summaries") or []
    print(f"trades = {len(trades)}")

    closes = [c["close"] for c in candles]
    index_by_time = {c["time"]: i for i, c in enumerate(candles)}

    rows = []
    for t in trades:
        entry = t.get("entry")
        stop = t.get("stop_loss")
        target = t.get("take_profit")
        if not (entry and stop and target):
            continue
        ts = entry_time(t)
        # Nearest bar at or before the entry timestamp.
        idx = None
        if ts is not None:
            for probe in range(0, 5):
                if ts - probe * 60 in index_by_time:
                    idx = index_by_time[ts - probe * 60]
                    break
            if idx is None:
                candidates = [i for i, c in enumerate(candles) if c["time"] <= ts]
                idx = candidates[-1] if candidates else None
        rank = None
        if idx is not None and idx > 220:
            rank = bandwidth_rank(closes[:idx + 1])

        tp_pct = abs(float(target) - float(entry)) / float(entry)
        sl_pct = abs(float(entry) - float(stop)) / float(entry)
        if tp_pct <= 0 or sl_pct <= 0:
            continue
        baseline = sl_pct / (tp_pct + sl_pct)
        notional = lots_for_balance(START_BALANCE) * LOT_SIZE * float(entry)
        fee = notional * MAKER_ROUND_TRIP
        direction = 1.0 if str(t.get("side")).upper() == "BUY" else -1.0
        gross = direction * (float(t.get("exit_price") or t.get("exit"))
                             - float(entry)) * lots_for_balance(START_BALANCE) * LOT_SIZE
        rows.append({
            "regime": classify(rank) if rank is not None else "unknown",
            "rank": rank,
            "win": gross - fee > 0,
            "gross": gross,
            "fee": fee,
            "net": gross - fee,
            "baseline": baseline,
            "tp_pct": tp_pct,
            "sl_pct": sl_pct,
            "strategy": t.get("strategy"),
            "reason": t.get("exit_reason"),
        })

    if not rows:
        print("no priced trades")
        return

    def summarize(label, subset):
        n = len(subset)
        if not n:
            print(f"  {label:22s} n=0")
            return
        wins = sum(1 for r in subset if r["win"])
        gross = sum(r["gross"] for r in subset)
        fee = sum(r["fee"] for r in subset)
        net = sum(r["net"] for r in subset)
        base = sum(r["baseline"] for r in subset) / n
        wr = 100.0 * wins / n
        fee_share = (100.0 * fee / gross) if gross > 0 else float("inf")
        edge = wr - 100.0 * base
        print(
            f"  {label:22s} n={n:3d}  WR={wr:6.2f}%  base={100*base:6.2f}%  "
            f"edge={edge:+6.2f}pp  net={net:+8.4f}  fee/gross={fee_share:6.1f}%"
        )

    print()
    print("--- ALL ---")
    summarize("all", rows)

    print()
    print("--- BY VOLATILITY REGIME (bandwidth percentile at entry) ---")
    for name in ("compressed", "normal", "expanded", "unknown"):
        summarize(name, [r for r in rows if r["regime"] == name])

    print()
    print("--- GATED: keep only regimes that beat their own baseline ---")
    keep = []
    for name in ("compressed", "normal", "expanded"):
        subset = [r for r in rows if r["regime"] == name]
        if not subset:
            continue
        wr = sum(1 for r in subset if r["win"]) / len(subset)
        base = sum(r["baseline"] for r in subset) / len(subset)
        if wr > base:
            keep.append(name)
    print(f"  kept: {keep or 'none'}")
    summarize("gated book", [r for r in rows if r["regime"] in keep])
    summarize("rejected book", [r for r in rows if r["regime"] not in keep])

    print()
    print("--- EXIT REASONS ---")
    reasons = {}
    for r in rows:
        reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    print("  ", reasons)

    print()
    print("--- PER TRADE ---")
    for i, r in enumerate(rows, 1):
        rank_text = "-" if r["rank"] is None else f"{r['rank']:.2f}"
        print(f"  {i:>2} {str(r['strategy'])[:22]:22s} {r['regime']:11s} "
              f"rank={rank_text:>4s} "
              f"tp={r['tp_pct']:.3%} sl={r['sl_pct']:.3%} net={r['net']:+.4f} "
              f"{r['reason']}")


if __name__ == "__main__":
    main()
