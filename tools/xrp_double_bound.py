"""What would it take to double in a week with >= 80% probability?

Two independent checks:

1. A proof-level bound. If every trade has expectation <= 0, the balance is
   a supermartingale, so optional stopping at the first hit of {ruin, 2x}
   gives  2*q <= E[B_T] <= 1  =>  q <= 0.5. No filter, geometry, sizing
   rule or strategy can beat that: the ceiling for a zero-edge system is
   50%, and every book measured in this repo has negative edge.

2. The edge that would break it. The dynamic program below is the best
   possible use of a book (optimal stake every trade, ruin absorbing,
   limited number of trades), so it upper-bounds any real implementation.
   Sweep (p, reward:risk) to find what reaches 80% in 7 days, then check
   whether that book exists in the archive.

Run:  ./.venv/Scripts/python.exe -X utf8 tools/xrp_double_bound.py
"""

from __future__ import annotations

import functools
import sys

sys.path.insert(0, ".")

GRID = 200          # balance-ratio cells over [0, 2]
TARGET = 2.0


def _val(V: list[float], r: float, step: float) -> float:
    """Interpolated value of being at balance ratio r."""
    if r >= TARGET:
        return 1.0
    if r <= 0.0:
        return 0.0
    x = r / step
    i = int(x)
    if i >= len(V) - 1:
        return V[-1]
    frac = x - i
    return V[i] * (1.0 - frac) + V[i + 1] * frac


@functools.lru_cache(maxsize=4096)
def dp_max(p: float, b: float, n: int, f_max: float = 1.0, f_step: float = 0.02) -> float:
    """Max P(reach 2x before ruin) in n trades.

    p  : probability a trade wins
    b  : win size / loss size (both as fractions of the amount risked)
    f  : fraction of the *balance* risked on a trade (chosen by the DP)
    """
    if p <= 0.0 or b <= 0.0 or n <= 0:
        return 0.0
    step = TARGET / GRID
    V = [0.0] * (GRID + 1)
    V[GRID] = 1.0
    stakes = [f_step * k for k in range(1, int(round(f_max / f_step)) + 1)]
    for _ in range(n):
        nxt = [0.0] * (GRID + 1)
        nxt[GRID] = 1.0
        for i in range(GRID):
            r = i * step
            best = V[i]                       # allowed to stop betting
            if r > 0.0:
                for f in stakes:
                    up = r * (1.0 + f * b)
                    dn = r * (1.0 - f)
                    v = p * _val(V, up, step) + (1.0 - p) * _val(V, dn, step)
                    if v > best:
                        best = v
            nxt[i] = best
        V = nxt
    return _val(V, 1.0, step)


def breakeven_p(b: float) -> float:
    """Win rate at which a book with reward:risk b has zero expectation."""
    return 1.0 / (1.0 + b)


COST = 0.000525   # maker round trip 0.0004 + spread 0.000125, per round trip

# Measured books, as actually traded: (label, p, tp %, sl %, trades per week).
# Reward:risk and breakeven are derived WITH the cost, because ignoring it
# makes a losing book look like a winning one.
BOOKS = [
    ("1h swing   (0.40/1.20, 1.9/wk)", 0.8113, 0.004000, 0.012000, 2),
    ("15m edge   (0.40/1.20, 5.5/wk)", 0.7064, 0.004000, 0.012000, 6),
    ("15m best-P (1.25/4.0 ATR, 21/wk)", 0.7560, 0.005008, 0.016025, 21),
    ("15m 81%cls (0.75/3.0 ATR, 31/wk)", 0.8120, 0.002957, 0.011820, 31),
    ("15m 92%cls (0.50/6.0 ATR, 10/wk)", 0.9240, 0.002505, 0.032900, 10),
]


def geometry(tp: float, sl: float) -> tuple[float, float]:
    """(reward:risk after cost, breakeven win rate) for a tp/sl pair."""
    win, loss = tp - COST, sl + COST
    b = win / loss if loss > 0 else 0.0
    return b, (1.0 / (1.0 + b) if b > 0 else 1.0)


def main() -> None:
    print("=" * 78)
    print("1. THE ZERO-EDGE CEILING: q <= 0.5  (optional stopping)")
    print("=" * 78)
    print("If each trade has expectation <= 0 the balance is a supermartingale.")
    print("Stop at ruin (0) or target (2). Then E[B_T] <= B_0 = 1 and")
    print("B_T >= 2 on success, so  2q <= 1  ->  q <= 50%.\n")
    print("Check: DP over *fair* books (p exactly at breakeven) never exceeds 0.5")
    for b in (0.25, 1.0, 3.0):
        be = breakeven_p(b)
        q = dp_max(be, b, 40)
        print(f"   fair book  reward:risk {b:>5.2f}  p={be:>6.1%}  -> P(double) = {q:>6.2%}"
              f"  {'OK <= 50%' if q <= 0.5001 else 'BOUND VIOLATED'}")

    print("\n" + "=" * 78)
    print("2. MEASURED BOOKS vs THE BOUND (whole lots, real trade counts)")
    print("=" * 78)
    print(f"{'book':<34}{'p':>7}{'edge':>9}{'EV/trade':>10}{'trades':>7}{'P(double)':>11}")
    for label, p, tp, sl, n in BOOKS:
        b, be = geometry(tp, sl)
        edge_pp = (p - be) * 100.0
        ev = p * (tp - COST) - (1.0 - p) * (sl + COST)
        q = dp_max(p, b, n)
        print(f"{label:<34}{p:>7.1%}{edge_pp:>+8.2f}pp{100 * ev:>+9.4f}%{n:>7}{q:>11.1%}")
    print("\nNote the 1h book: the only row with a POSITIVE edge, and the DP still")
    print("scores it 0% because 1.9 trades/week cannot fit the 3 wins it needs.")
    print("Every book fast enough to double inside 7 days has a negative edge.")

    print("\n" + "=" * 78)
    print("3. WHAT EDGE WOULD REACH 80% IN SEVEN DAYS?")
    print("=" * 78)
    print(f"{'trades/wk':>10}{'reward:risk':>13}{'needed p':>10}{'breakeven':>11}"
          f"{'edge pp':>9}{'P(double)':>11}")
    hits = []
    for n in (2, 6, 21, 31):
        for b in (0.25, 0.5, 1.0, 2.0):
            lo, hi = breakeven_p(b), 0.999
            if dp_max(hi, b, n, f_max=1.0) < 0.80:
                continue
            for _ in range(14):                     # bisect the required p
                mid = 0.5 * (lo + hi)
                if dp_max(mid, b, n) >= 0.80:
                    hi = mid
                else:
                    lo = mid
            hits.append((n, b, hi))
            print(f"{n:>10}{b:>13.2f}{hi:>10.1%}{breakeven_p(b):>11.1%}"
                  f"{100 * (hi - breakeven_p(b)):>+8.1f}{dp_max(hi, b, n):>11.1%}")

    print("\nReality check on those requirements:")
    edges = []
    for label, p, tp, sl, n in BOOKS:
        b, be = geometry(tp, sl)
        edges.append(((p - be) * 100.0, label, n))
    edges.sort(reverse=True)
    print(f"  best edge actually measured: {edges[0][0]:+.2f}pp  ({edges[0][1]}, {edges[0][2]} trades/wk)")
    fast = [(e, l, n) for e, l, n in edges if n >= 21]
    print(f"  best edge in a book fast enough to double in 7 days: {fast[0][0]:+.2f}pp  ({fast[0][1]})")
    if hits:
        need = min(h - breakeven_p(b) for _, b, h in hits) * 100.0
        print(f"  smallest edge that reaches 80%: {need:+.1f}pp")
        print(f"  shortfall against the fast book: {need - fast[0][0]:+.1f}pp")
        print(f"  i.e. it needs ~{1 + (need - fast[0][0]) / abs(fast[0][0]):.1f}x the edge that exists")


if __name__ == "__main__":
    main()
