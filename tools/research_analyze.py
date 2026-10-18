"""What the research corpus is FOR: after-fee expectancy per strategy.

THE QUESTION THIS ANSWERS
-------------------------
The live funnel returns ~18 trades per 94 days, because the fee wall
refuses 85.5% of candidates before anyone can see what they would
have done. So the question "does this strategy have an edge that
survives costs?" was unanswerable -- there was nothing to average.

With the corpus it is answerable, and per candidate:

    R_realised  = configured reward/risk on a winner, -1 on a loser
    fee_toll_R  = round_trip_fee / stop_fraction
    net_R       = R_realised - fee_toll_R

`fee_toll_R` is the key term and it is usually enormous. A 0.066%
stop against a 0.118% round trip carries a toll of 1.79R -- the trade
must win more than 64% of the time just to break even, regardless of
how good the signal is.

WHY THAT MATTERS MORE THAN A WIN RATE
-------------------------------------
A strategy can show 47.6% fee-free wins and still be unprofitable,
because the wins are too small relative to the toll. Conversely a
40% win rate can be profitable when the stop is wide. Reporting the
fee-free win rate alone is how a losing strategy gets mistaken for a
candidate -- so this tool reports net_R FIRST and win rate second.

HONEST LIMITS
-------------
  * In-sample, single archive. This says "these entries, replayed on
    this data" and nothing about out-of-sample.
  * Labels assume stop-before-target within a bar, which is
    conservative and biases results DOWNWARD.
  * A positive net_R here is a necessary condition for a strategy to
    be worth trading, not a sufficient one. It does not model
    slippage, funding, partial fills or the fact that the live
    position would have been sized differently.

Usage:
    python -X utf8 -m tools.research_analyze
    python -X utf8 -m tools.research_analyze --rate 0.0059
"""

import argparse
import glob
import json
import os
from collections import defaultdict

RESEARCH_DIR = "data/research"

# Delta list taker incl. 18% GST (config/instruments.py).
LIST_TAKER = 0.0005 * 1.18


def load(paths):
    rows = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("outcome"):
                        row["_source"] = os.path.basename(path)
                        rows.append(row)
        except OSError:
            continue
    return rows


def evaluate(row, rate):
    """Realised R minus the fee toll, for one candidate."""
    outcome = row.get("outcome")
    stop_fraction = row.get("stop_fraction") or 0.0
    entry = row.get("entry")
    stop = row.get("stop")
    target = row.get("target")

    risk = None
    if entry and stop and target:
        risk = abs(float(entry) - float(stop))
        reward = abs(float(target) - float(entry))
    elif stop_fraction:
        # No explicit geometry on this row: fall back to the recorded
        # fraction, which is the same quantity expressed in percent.
        risk = float(stop_fraction) * float(entry or 0.0)

    if not risk:
        return None

    if outcome == "target":
        gross_r = reward / risk if (entry and stop and target) else 0.0
    elif outcome == "stop":
        gross_r = -1.0
    else:
        # Unresolved: exclude rather than score it as a loss or a win.
        return None

    stop_frac = (risk / float(entry)) if entry else stop_fraction
    if not stop_frac:
        return None
    toll = (rate * 2.0) / stop_frac
    return {
        "gross_r": gross_r,
        "toll_r": toll,
        "net_r": gross_r - toll,
        "side": row.get("side"),
        "strategy": row.get("strategy"),
        "refused_by": row.get("refused_by"),
        "stop_fraction": stop_frac,
        "mfe_r": row.get("mfe_r"),
    }


def summarise(scored):
    n = len(scored)
    if n == 0:
        return None
    wins = sum(1 for s in scored if s["gross_r"] > 0)
    net = sum(s["net_r"] for s in scored) / n
    gross = sum(s["gross_r"] for s in scored) / n
    toll = sum(s["toll_r"] for s in scored) / n
    longs = [s for s in scored if str(s["side"]).upper() in ("BUY", "LONG")]
    shorts = [s for s in scored if str(s["side"]).upper() in ("SELL", "SHORT")]
    return {
        "n": n,
        "wins": wins,
        "wr": wins / n,
        "gross_r": gross,
        "toll_r": toll,
        "net_r": net,
        "net_long": (sum(s["net_r"] for s in longs) / len(longs)) if longs else None,
        "net_short": (sum(s["net_r"] for s in shorts) / len(shorts)) if shorts else None,
        "n_long": len(longs),
        "n_short": len(shorts),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--rate", type=float, default=LIST_TAKER,
                        help="per-side fee as a decimal (default Delta list taker)")
    parser.add_argument("--dir", default=RESEARCH_DIR)
    args = parser.parse_args(argv)

    paths = sorted(glob.glob(os.path.join(args.dir, "*.jsonl")))
    if not paths:
        print(f"no corpus files under {args.dir}/ -- run tools.research_scan --write first")
        return 1

    rows = load(paths)
    if not rows:
        print(f"{len(paths)} file(s) found but no labelled rows")
        return 1

    scored = [s for s in (evaluate(r, args.rate) for r in rows) if s]
    if not scored:
        print("no candidates could be scored (missing geometry)")
        return 1

    print("=" * 88)
    print("RESEARCH CORPUS -- AFTER-FEE EXPECTANCY")
    print("=" * 88)
    print(f"corpus files   {len(paths)}")
    print(f"labelled rows  {len(rows):,}")
    print(f"scored         {len(scored):,}")
    print(f"fee/side       {args.rate * 100:.4f}%   round trip {args.rate * 2 * 100:.4f}%")
    print()
    print(f"{'strategy':<24} {'n':>5} {'WR%':>6} {'grossR':>8} {'tollR':>8} "
          f"{'NET R':>8} {'verdict':>9}")
    print("-" * 88)

    by_strategy = defaultdict(list)
    for s in scored:
        by_strategy[s["strategy"] or "?"].append(s)

    ranked = []
    for name, items in by_strategy.items():
        stats = summarise(items)
        if stats:
            ranked.append((name, stats))
    ranked.sort(key=lambda kv: kv[1]["net_r"], reverse=True)

    for name, st in ranked:
        verdict = "USABLE" if st["net_r"] > 0 else "loses"
        print(f"{name[:24]:<24} {st['n']:>5} {st['wr'] * 100:>5.1f}% "
              f"{st['gross_r']:>8.3f} {st['toll_r']:>8.3f} "
              f"{st['net_r']:>+8.3f} {verdict:>9}")

    overall = summarise(scored)
    print("-" * 88)
    print(f"{'ALL':<24} {overall['n']:>5} {overall['wr'] * 100:>5.1f}% "
          f"{overall['gross_r']:>8.3f} {overall['toll_r']:>8.3f} "
          f"{overall['net_r']:>+8.3f}")

    print("\nby side:")
    print(f"{'LONG':<12} n={overall['n_long']:>5}  net_R "
          f"{overall['net_long']:+.3f}" if overall["net_long"] is not None else "")
    print(f"{'SHORT':<12} n={overall['n_short']:>5}  net_R "
          f"{overall['net_short']:+.3f}" if overall["net_short"] is not None else "")

    print("\nwhat the fee toll is doing:")
    print(f"  average toll {overall['toll_r']:.3f}R per trade -- a strategy must")
    print(f"  win more than {overall['toll_r'] / (1 + overall['toll_r']) * 100:.1f}% of the time "
          f"just to break even")

    # What a fee discount would be worth, since the operator has one.
    print("\nsensitivity -- net R if the fee were:")
    for pct in (args.rate * 100, 0.045, 0.030, 0.020, 0.010, 0.005):
        alt = pct / 100.0
        alt_scored = [s for s in (evaluate(r, alt) for r in rows) if s]
        alt_by = defaultdict(list)
        for s in alt_scored:
            alt_by[s["strategy"] or "?"].append(s)
        winners = []
        for name, items in alt_by.items():
            st = summarise(items)
            if st and st["net_r"] > 0:
                winners.append((name, st["n"], st["net_r"]))
        winners.sort(key=lambda x: -x[1])
        tag = " (list)" if abs(pct - args.rate * 100) < 1e-9 else ""
        print(f"  {pct:>6.3f}%/side{tag}: {len(winners)} profitable  " +
              (f"best {winners[0][0]} n={winners[0][1]} net {winners[0][2]:+.3f}R"
               if winners else "none"))

    print("\nNOTE: in-sample, single archive. Stop-before-target within a bar is")
    print("assumed, which biases these numbers DOWNWARD. A positive net_R is")
    print("necessary for a strategy to be tradeable, not sufficient.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
