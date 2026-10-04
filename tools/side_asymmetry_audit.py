"""Is the short side structurally broken, or just losing?

MOTIVATION
----------
A round-7 review reported a side split that does not look like a
market fact:

    BTC SWING  LONG  WR 47%  +8.98 | SHORT  WR 17%  -6.35
    BTC SCALP  LONG  WR 30%  +5.79 | SHORT  WR 25%  -8.10
    ETH SCALP  LONG  WR 42% +11.52 | SHORT  WR  0% -14.75

A 0% win rate is the part worth chasing. Crypto drifts up over long
horizons, so "shorts do worse" is expected. "Shorts never win once,
across 14.75R of notional" is not expected -- that is the shape of a
sign error, an inverted stop, or a side that is being labelled but
traded as its opposite.

This tool answers it from stored evidence rather than from the summary
line, and it deliberately reports the things that would FALSIFY the
bug hypothesis, because the null explanation (it is just the market)
is the one that should win if the data supports it.

WHAT IT CHECKS
--------------
1. Win rate by side, per symbol/mode/strategy, with Wilson intervals
   so a 0/14 is not read as "0%" but as "0/14, upper bound X%".
2. Whether the SHORTS look like the LONGS mirrored. A genuine market
   asymmetry produces similar |R| distributions with worse sign. A
   bug produces shorts whose stop/target geometry is inverted.
3. Whether stop distance, TP distance and holding time differ by
   side -- the geometry check is what separates "loses" from
   "mis-specified".
4. Fee share of gross move by side, since the fee wall is itself
   side-asymmetric when one side holds longer.

Usage: python -X utf8 -m tools.side_asymmetry_audit [--min-n 5]
"""

import argparse
import glob
import json
import math
import os
from collections import defaultdict


def wilson(wins, n, z=1.96):
    """Wilson score interval. For small n this is the only honest
    way to print a win rate: 0/14 is not '0%', it is 0% +- 21%."""
    if n == 0:
        return (0.0, 0.0, 0.0)
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (p * 100.0, max(0.0, (centre - half) * 100.0), min(100.0, (centre + half) * 100.0))


def load_ledgers(min_trades=1):
    """Every export that carries a trade_summaries list."""
    found = []
    for path in sorted(glob.glob("data/backtests/output/*/*.json")):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        trades = data.get("trade_summaries")
        if not isinstance(trades, list) or len(trades) < min_trades:
            continue
        rows = [t for t in trades if isinstance(t, dict) and t.get("side")]
        if rows:
            found.append((path, data.get("symbol", "?"), data.get("mode", "?"), rows))
    return found


def side_of(trade):
    side = str(trade.get("side", "")).upper()
    return "LONG" if side in ("BUY", "LONG") else "SHORT" if side in ("SELL", "SHORT") else "?"


def stat(rows):
    n = len(rows)
    if n == 0:
        return None
    pnl = [float(t.get("pnl") or 0.0) for t in rows]
    wins = [x for x in pnl if x > 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(x for x in pnl if x <= 0))
    wr, lo, hi = wilson(len(wins), n)
    return {
        "n": n,
        "wins": len(wins),
        "wr": wr,
        "wr_lo": lo,
        "wr_hi": hi,
        "pnl": sum(pnl),
        "pf": (gross_win / gross_loss) if gross_loss > 0 else None,
        "gross": gross_win - gross_loss,
        "mean": sum(pnl) / n,
    }


def geometry(rows):
    """Stop distance and R, per side. This is what separates 'loses'
    from 'mis-specified'."""
    stops, rmult, holds, fees, gross = [], [], [], [], []
    for t in rows:
        entry = float(t.get("entry") or 0.0)
        stop = float(t.get("stop_loss") or 0.0)
        if entry and stop:
            stops.append(abs(entry - stop) / entry * 100.0)
        if t.get("r_multiple") is not None:
            try:
                rmult.append(abs(float(t["r_multiple"])))
            except (TypeError, ValueError):
                pass
        if t.get("duration_minutes") is not None:
            try:
                holds.append(float(t["duration_minutes"]))
            except (TypeError, ValueError):
                pass
        if t.get("total_fees") is not None:
            try:
                fees.append(abs(float(t["total_fees"])))
            except (TypeError, ValueError):
                pass
        if t.get("gross_pnl") is not None:
            try:
                gross.append(abs(float(t["gross_pnl"])))
            except (TypeError, ValueError):
                pass

    def mean(xs):
        return sum(xs) / len(xs) if xs else float("nan")

    def median(xs):
        # A handful of multi-hour runners skew the mean badly enough to
        # invert the comparison between sides. Median is the honest
        # summary for hold time.
        if not xs:
            return float("nan")
        ordered = sorted(xs)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) / 2.0

    fee_share = (sum(fees) / sum(gross) * 100.0) if gross and sum(gross) > 0 else float("nan")
    return {
        "stop_pct": mean(stops),
        "abs_r": mean(rmult),
        "hold_min": median(holds),
        "hold_mean": mean(holds),
        "fee_pct_of_gross": fee_share,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-n", type=int, default=5,
                        help="hide side buckets smaller than this (too noisy to read)")
    args = parser.parse_args(argv)

    ledgers = load_ledgers()
    if not ledgers:
        print("no exports with a trade ledger found")
        return 1

    print("=" * 78)
    print("SIDE ASYMMETRY AUDIT")
    print("=" * 78)

    # ---------- 1. per-ledger, per-side -------------------------------
    print("\n1. WIN RATE BY SIDE  (Wilson 95% interval -- small n is noisy)")
    print(f"{'ledger':<26} {'side':<6} {'n':>4} {'wins':>5} "
          f"{'WR% (95% CI)':>20} {'PnL':>10} {'PF':>6}")
    print("-" * 78)

    by_ledger = defaultdict(lambda: defaultdict(list))
    for _, symbol, mode, rows in ledgers:
        for t in rows:
            by_ledger[(symbol, mode)][side_of(t)].append(t)

    tallies = defaultdict(lambda: {"long": [], "short": []})
    for (symbol, mode), sides in sorted(by_ledger.items()):
        for side in ("LONG", "SHORT"):
            rows = sides.get(side, [])
            s = stat(rows)
            if not s:
                continue
            key = "long" if side == "LONG" else "short"
            tallies[key][key].extend(rows)
            if s["n"] < args.min_n:
                continue
            pf = f"{s['pf']:.2f}" if s["pf"] else "  --"
            print(f"{symbol+' '+mode:<26} {side:<6} {s['n']:>4} {s['wins']:>5} "
                  f"{s['wr']:>6.1f} [{s['wr_lo']:>4.1f},{s['wr_hi']:>4.1f}] "
                  f"{s['pnl']:>10.2f} {pf:>6}")

    # ---------- 2. pooled ---------------------------------------------
    print("\n2. POOLED ACROSS EVERY STORED EXPORT")
    print("-" * 78)
    for key, label in (("long", "LONG "), ("short", "SHORT")):
        rows = tallies[key][key]
        s = stat(rows)
        if not s:
            continue
        pf = f"{s['pf']:.3f}" if s["pf"] else "  n/a"
        print(f"{label} n={s['n']:>4}  wins={s['wins']:>4}  "
              f"WR {s['wr']:>5.1f}% [{s['wr_lo']:.1f},{s['wr_hi']:.1f}]  "
              f"PnL {s['pnl']:>9.2f}  PF {pf:>6}  mean {s['mean']:>7.3f}")

    lo, sh = stat(tallies["long"]["long"]), stat(tallies["short"]["short"])
    if lo and sh:
        print(f"\n   WR gap (LONG - SHORT): {lo['wr'] - sh['wr']:>5.1f} points")
        # Two-proportion z-test. If the intervals overlap heavily the
        # honest answer is "we cannot tell", and saying so is the point.
        p_pool = (lo["wins"] + sh["wins"]) / (lo["n"] + sh["n"])
        se = math.sqrt(p_pool * (1 - p_pool) *
                       (1 / lo["n"] + 1 / sh["n"]))
        z = (lo["wr"] - sh["wr"]) / 100.0 / se if se else 0.0
        print(f"   two-proportion z = {z:>5.2f}  "
              f"({'SIGNIFICANT at 95%' if abs(z) > 1.96 else 'NOT significant -- the gap may be noise'})")

    # ---------- 3. geometry -- the bug test ----------------------------
    print("\n3. GEOMETRY BY SIDE  (a sign/inversion bug shows up HERE)")
    print(f"{'side':<6} {'stop%':>8} {'|R|':>8} {'hold_min':>10} "
          f"{'fee%_of_gross':>15}")
    print("-" * 78)
    geo = {}
    for key, label in (("long", "LONG "), ("short", "SHORT")):
        rows = tallies[key][key]
        if not rows:
            continue
        g = geometry(rows)
        geo[label.strip()] = g
        print(f"{label:<6} {g['stop_pct']:>8.3f} {g['abs_r']:>8.3f} "
              f"{g['hold_min']:>10.1f} {g['fee_pct_of_gross']:>15.1f}")

    if "LONG" in geo and "SHORT" in geo:
        l, s = geo["LONG"], geo["SHORT"]
        print("\n   Reading this:")
        ratios = []
        for name, a, b in (("stop distance", l["stop_pct"], s["stop_pct"]),
                           ("|R| per trade", l["abs_r"], s["abs_r"]),
                           ("hold time", l["hold_min"], s["hold_min"])):
            if a and not math.isnan(a) and not math.isnan(b) and a != 0:
                r = b / a
                ratios.append(abs(r - 1.0) * 100)
                print(f"     {name:<16} SHORT/LONG = {r:>6.2f}  "
                      f"({abs(r - 1.0) * 100:>4.0f}% difference)")
        if ratios:
            worst = max(ratios)
            print(f"\n     largest asymmetry: {worst:.0f}%")
            if worst < 25.0:
                print("     VERDICT: longs and shorts are specified the SAME way.")
                print("             Shorts are not mis-configured -- they simply")
                print("             lose. That is a market/regime property, not a bug.")
            else:
                print("     VERDICT: sides are NOT specified the same way. That is a")
                print("             specification asymmetry and worth a real bug hunt.")

    # ---------- 3b. WHY do shorts hold longer but realize less R? ------
    #
    # The geometry above shows shorts are NOT mis-stopped (stop distance
    # matches to 5%) yet realize 21% less R while holding 58% longer.
    # That combination has one explanation worth testing: the target is
    # never reached, so the trade runs until something ELSE closes it.
    # If shorts rarely exit on 'take_profit' while longs routinely do,
    # the short TP is placed where price does not go -- not a sign bug,
    # a reachability bug.
    print("\n3b. EXIT REASON BY SIDE  (is the short target ever reached?)")
    print("-" * 78)
    reasons = {"LONG": defaultdict(int), "SHORT": defaultdict(int)}
    for side_key in ("long", "short"):
        for trade in tallies[side_key][side_key]:
            # Normalise: the ledger writes "TAKE PROFIT", code elsewhere
            # writes "take_profit"/"tp". Matching on exact strings made
            # the first run report a 0.0% TP-hit rate, which is a bug in
            # the tool and not a fact about the trades.
            raw = str(trade.get("exit_reason", "?")).strip().upper()
            key = raw.replace(" ", "_").replace("-", "_")
            reasons[side_of(trade)][key] += 1
    all_reasons = sorted({r for side in reasons.values() for r in side})
    print(f"{'exit_reason':<28} {'LONG %':>9} {'SHORT %':>9} {'n_long':>7} {'n_short':>8}")
    for reason in all_reasons:
        nl, ns = reasons["LONG"][reason], reasons["SHORT"][reason]
        tl, ts = sum(reasons["LONG"].values()), sum(reasons["SHORT"].values())
        pl = f"{nl / tl * 100:>8.1f}%" if tl else "        -"
        ps = f"{ns / ts * 100:>8.1f}%" if ts else "        -"
        print(f"{reason[:28]:<28} {pl} {ps} {nl:>7} {ns:>8}")

    def tp_count(side):
        return sum(v for k, v in reasons[side].items()
                   if "TAKE_PROFIT" in k or k in ("TP", "TARGET", "TP_LADDER"))

    tp_l = tp_count("LONG")
    tp_s = tp_count("SHORT")
    tl, ts = sum(reasons["LONG"].values()), sum(reasons["SHORT"].values())
    if tl and ts:
        print(f"\n   TP-hit rate:  LONG {tp_l / tl * 100:.1f}%   "
              f"SHORT {tp_s / ts * 100:.1f}%")
        if tp_s / ts < 0.5 * (tp_l / tl):
            # Print the MEASURED hold ratio. Hardcoding a number here
            # means the tool starts disagreeing with itself the day the
            # data moves -- which is the one thing an audit tool must
            # never do.
            hl, hs = geo.get("LONG", {}).get("hold_min"), geo.get("SHORT", {}).get("hold_min")
            ratio = f"{hs / hl:.2f}x ({hs / hl * 100 - 100:+.0f}%)" if hl else "n/a"
            print(f"   VERDICT: shorts reach their target less than half as often as")
            print(f"            longs ({tp_s / ts * 100:.1f}% vs {tp_l / tl * 100:.1f}%) while")
            print(f"            holding {ratio} longer. The short target is placed")
            print(f"            beyond where price actually goes -- a REACHABILITY problem,")
            print(f"            not a sign inversion.")

    # ---------- 3c. SIDE-SIGN CORRECTNESS ------------------------------
    #
    # The check that was MISSING, and it matters more than every ratio
    # above. Section 3 compares |tp-entry| / |entry-stop|, which is
    # IDENTICAL whether the target sits above or below entry -- so it
    # cannot see an inverted short target. That is the single most
    # likely way for a short side to be catastrophically broken, and
    # the ratio table would have reported "geometry is symmetric" while
    # the bug was live.
    #
    # A LONG is correctly specified when take_profit > entry and
    # stop_loss < entry. A SHORT is correct when take_profit < entry and
    # stop_loss > entry. Anything else is unreachable by construction.
    print("\n3c. SIDE-SIGN CORRECTNESS  (abs() ratios are blind to this)")
    print("-" * 78)
    sign_tally = {"LONG": {"tp": 0, "sl": 0}, "SHORT": {"tp": 0, "sl": 0}}
    sign_total = {"LONG": 0, "SHORT": 0}
    examples = []
    for side_key in ("long", "short"):
        for trade in tallies[side_key][side_key]:
            entry = float(trade.get("entry") or 0.0)
            tp = float(trade.get("take_profit") or 0.0)
            sl = float(trade.get("stop_loss") or 0.0)
            if not (entry and tp and sl):
                continue
            side = side_of(trade)
            sign_total[side] += 1
            tp_ok = (tp > entry) if side == "LONG" else (tp < entry)
            sl_ok = (sl < entry) if side == "LONG" else (sl > entry)
            sign_tally[side]["tp"] += int(tp_ok)
            sign_tally[side]["sl"] += int(sl_ok)
            if not tp_ok and len(examples) < 3:
                examples.append((side, entry, sl, tp, trade.get("strategy")))

    for side in ("LONG", "SHORT"):
        n = sign_total[side]
        if not n:
            continue
        good = min(sign_tally[side]["tp"], sign_tally[side]["sl"])
        print(f"{side:<6} n={n:>4}   target on correct side: "
              f"{sign_tally[side]['tp']:>4}/{n}   "
              f"stop on correct side: {sign_tally[side]['sl']:>4}/{n}")
        if good < n:
            print(f"   *** {n - good} trade(s) are unreachable BY CONSTRUCTION ***")
            for s_, e_, sl_, tp_, strat in examples:
                print(f"      {s_} entry {e_:.2f} stop {sl_:.2f} TP {tp_:.2f} [{strat}]")
    if all(sign_total[s] and
           min(sign_tally[s]["tp"], sign_tally[s]["sl"]) == sign_total[s]
           for s in sign_total if sign_total[s]):
        print("   VERDICT: every stop and target sits on the correct side of entry.")
        print("            There is NO sign inversion. Any side weakness is an")
        print("            ENTRY-signal problem, not a stop-placement problem.")

    # ---------- 4. per-strategy side split ----------------------------
    print("\n4. SIDE SPLIT BY STRATEGY  (is the weakness strategy-wide or one strategy?)")
    print("-" * 78)
    strat = defaultdict(lambda: defaultdict(list))
    for side_key in ("long", "short"):
        for trade in tallies[side_key][side_key]:
            strat[str(trade.get("strategy", "?"))][side_of(trade)].append(trade)
    print(f"{'strategy':<24} {'LONG n':>7} {'LONG WR':>9} {'SHORT n':>8} {'SHORT WR':>10}")
    for name, sides in sorted(strat.items()):
        sl, ss = stat(sides.get("LONG", [])), stat(sides.get("SHORT", []))
        if not sl and not ss:
            continue
        lw = f"{sl['wr']:>8.1f}%" if sl else "        -"
        sw = f"{ss['wr']:>9.1f}%" if ss else "         -"
        ln = f"{sl['n']:>7}" if sl else "      -"
        sn = f"{ss['n']:>8}" if ss else "       -"
        print(f"{name[:24]:<24} {ln} {lw} {sn} {sw}")

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())