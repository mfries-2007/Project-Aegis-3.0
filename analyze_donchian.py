"""Measure how well each Donchian confirmation filter separates
winners from losers, on a cached trade ledger.

Reads data/reports/xrp_donchian_trades.json (written by dump_donchian.py)
and reports WR / PF / netR per filter value. DEV ONLY -- this file is the
dev ledger and nothing here ever reads the holdout.

    python analyze_donchian.py
"""
import json
import os
import sys

from collections import defaultdict

CACHE = "data/reports/xrp_donchian_trades.json"


def _r(trade):
    return float(trade.get("r_multiple") or 0.0)


def _group(trades, key_fn, label):
    buckets = defaultdict(list)
    for t in trades:
        buckets[key_fn(t)].append(t)
    print(f"\n--- {label} ---")
    print(f"{'value':22s} {'n':>4s} {'WR':>7s} {'PF':>7s} {'netR':>8s} {'avgR':>7s}")
    for key in sorted(buckets, key=lambda k: -len(buckets[k])):
        rows = buckets[key]
        n = len(rows)
        if n < 3:
            continue
        wins = [r for r in (_r(t) for t in rows) if r > 0]
        losses = [r for r in (_r(t) for t in rows) if r <= 0]
        wr = 100.0 * len(wins) / n
        gp = sum(wins)
        gl = abs(sum(losses))
        pf = gp / gl if gl else float("inf")
        net = sum(_r(t) for t in rows)
        avg = net / n
        print(f"{str(key):22s} {n:4d} {wr:6.1f}% {pf:7.3f} {net:+8.3f} {avg:+7.3f}")


def _bucket(value, edges):
    """Label `value` by which half-open interval it falls in."""
    if value is None:
        return "none"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "none"
    prev = float("-inf")
    for edge in list(edges) + [float("inf")]:
        if prev <= v < edge:
            label = f"{prev:g}-{edge:g}" if edge != float("inf") else f">={prev:g}"
            return label
        prev = edge
    return "none"


def _pct(value, base):
    """`value` as a percentage of `base`, binned on a shared scale.

    Absolute indicator values drift with the instrument's price level,
    and XRP moved 1.25 -> 1.60 across this window. Expressing ATR, MACD
    and EMA distance as a fraction of entry price makes the ladder
    comparable across the whole ledger instead of confounding
    volatility with trend.
    """
    if value is None or base is None or base <= 0:
        return "none"
    try:
        v = float(value) / float(base) * 100.0
    except (TypeError, ValueError):
        return "none"
    return _bucket(v, (0.02, 0.05, 0.10, 0.20, 0.50))


def main():
    if not os.path.exists(CACHE):
        print(f"no cache at {CACHE} -- run dump_donchian.py first")
        return 1
    with open(CACHE) as fh:
        data = json.load(fh)
    trades = data.get("trades") or []
    db = [t for t in trades if "donchian" in str(t.get("strategy", "")).lower()]
    print(f"ledger {data.get('days')}d / balance {data.get('balance')}: "
          f"{len(db)} Donchian trades, "
          f"WR {100*sum(1 for t in db if _r(t)>0)/max(len(db),1):.1f}%")

    def ef(t):
        return t.get("entry_factors") or {}

    def entry(t):
        try:
            return float(t.get("entry"))
        except (TypeError, ValueError):
            return None

    _group(db, lambda t: str(t.get("regime") or "?"), "regime")
    _group(db, lambda t: _bucket(ef(t).get("rsi14"), (30, 45, 60, 70)),
           "RSI14 band")
    _group(db, lambda t: _pct(ef(t).get("atr14"), entry(t)), "ATR14 % of entry")
    _group(db, lambda t: _pct(ef(t).get("macd"), entry(t)), "MACD % of entry")
    _group(db, lambda t: _pct(ef(t).get("ema20"), entry(t)), "EMA20 distance %")
    _group(db, lambda t: _pct(ef(t).get("ema50"), entry(t)), "EMA50 distance %")
    _group(db, lambda t: _bucket(ef(t).get("risk_score"), (10, 20, 30, 40, 50)),
           "risk_score band")
    _group(db, lambda t: _bucket(ef(t).get("confidence"), (50, 60, 70, 80, 90)),
           "confidence band")
    _group(db, lambda t: _bucket(t.get("lots"), (10, 20, 30, 40)), "lots")

    # -------------------------------------------------------------
    # LOSS STRUCTURE. Win rate alone does not say where the money goes:
    # a strategy can have a mediocre WR and still be profitable if the
    # winners are large and the losers small. The R distribution and the
    # exit reason tell that story, so attribute the PnL by both.
    # -------------------------------------------------------------
    _group(db, lambda t: str(t.get("exit_reason") or "?"), "exit reason")
    print("\n--- R distribution (every Donchian trade) ---")
    rs = sorted(_r(t) for t in db)
    print(f"  min={rs[0]:+.2f}  p25={rs[len(rs)//4]:+.2f}  "
          f"median={rs[len(rs)//2]:+.2f}  p75={rs[3*len(rs)//4]:+.2f}  "
          f"max={rs[-1]:+.2f}")
    print(f"  wins={sum(1 for r in rs if r > 0)}  "
          f"losses={sum(1 for r in rs if r <= 0)}  "
          f"breakeven={sum(1 for r in rs if r == 0)}")
    print(f"  sum of winners={sum(r for r in rs if r > 0):+.2f}  "
          f"sum of losers={sum(r for r in rs if r <= 0):+.2f}  "
          f"net={sum(rs):+.2f}")
    # The asymmetry ratio: how many R the average winner makes vs the
    # average loser risks. Turtle systems live and die on this.
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    if wins and losses:
        print(f"  avg winner={sum(wins)/len(wins):+.2f}R  "
              f"avg loser={sum(losses)/len(losses):+.2f}R  "
              f"payoff ratio={sum(wins)/abs(sum(losses)):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())