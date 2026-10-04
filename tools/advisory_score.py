"""
Was the model's advice ever worth anything?

    python tools/advisory_score.py
    python tools/advisory_score.py --json
    python tools/advisory_score.py --min-trades 20

WHAT THIS COMPARES
------------------
`learning/advisor.py` records every candidate it is consulted about in
`data/learning/advisories.jsonl` -- 83,147 rows and growing. Each row
carries a verdict, a probability, a multiplier and whether the model was
trusted. Until now nothing ever read that file, so the model was
consulted tens of thousands of times and its advice was never scored
against anything.

The other side is `data/journal/trades.jsonl`: 1,298 closed trades with
an outcome and a realised P&L. This tool puts the two side by side and
answers the only question that matters: did the buckets the model
endorsed actually make money, and did the buckets it warned about
actually lose it?

THE JOIN IS BUCKET-LEVEL, AND THAT IS A REAL LIMITATION
--------------------------------------------------------
An advisory row has no trade identifier. It has `time`, `symbol`,
`strategy`, `side` and `regime`; a journal row has `timestamp`,
`symbol`, `strategy`, `recommendation` and `market_regime`. They share
no key, and none can be invented after the fact.

So this joins on (strategy, side), which is ALSO exactly the bucket
`advisor.VERDICT_BASES` uses to form a verdict in the first place
("strategy+side", "symbol+strategy+side"). That makes the comparison
apples-to-apples: the model's claim about a bucket is scored against
what that bucket actually did.

It is NOT a per-trade attribution. A bucket with 4 trades cannot say
which advice applied to which one. Every figure here is a statement
about a bucket, and the tool says so on every run rather than implying
a precision it does not have.

WHY IT REFUSES TO SCORE INSTEAD OF GUESSING
-------------------------------------------
`learning/meta_labeling.py` and the null-model gate exist because a
small sample produces a confident-looking number that means nothing.
The same discipline applies here: below `--min-trades` in a bucket, or
with no spread in verdicts at all, this reports INCONCLUSIVE and exits
non-zero. A tool that printed a verdict anyway would be the exact
failure mode the rest of this project keeps fixing.

R-MULTIPLES ARE NOT COMPUTED HERE
---------------------------------
The journal carries `realized_pnl` and `outcome` but no quantity, so
R per trade cannot be derived without inventing a position size. Win
rate and mean realised P&L are reported instead, and the P&L figure is
size-confounded -- stated in the output, not buried.

EXIT CODES
----------
0 = at least one bucket is scored and the model's ordering is testable.
1 = INCONCLUSIVE -- not enough evidence to say, or the ordering is
    flat/absent. Not a pass.
2 = an input could not be read at all.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MIN_TRADES_PER_BUCKET = 20

# Verdicts that mean "do not take this" and the ones that mean "take
# it", using the names advisor.advise() produces. Grouped rather than
# enumerated so an unrecognised verdict is reported rather than
# silently dropped into "other" and ignored.
POSITIVE = {"favour", "favourable", "take", "positive"}
NEGATIVE = {"avoid", "caution", "reduce", "negative"}


def _advisory_path():
    from core.paths import DATA_DIR

    return Path(DATA_DIR) / "learning" / "advisories.jsonl"


def _journal_path():
    from core.paths import DATA_DIR

    return Path(DATA_DIR) / "journal" / "trades.jsonl"


def load_advisories(path=None):
    """Streamed: the file is ~23MB and grows on every decision."""
    target = Path(path or _advisory_path())
    buckets = {}
    rows = 0
    unreadable = 0
    if not target.exists():
        return buckets, rows, unreadable
    with open(target, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                unreadable += 1
                continue
            rows += 1
            key = (row.get("strategy") or "<none>",
                   str(row.get("side") or "<none>").upper())
            bucket = buckets.setdefault(key, {
                "advisories": 0, "verdicts": {}, "multipliers": [],
                "probabilities": [], "trusted": 0,
            })
            bucket["advisories"] += 1
            verdict = str(row.get("verdict") or "<none>")
            bucket["verdicts"][verdict] = (
                bucket["verdicts"].get(verdict, 0) + 1
            )
            if isinstance(row.get("multiplier"), (int, float)):
                bucket["multipliers"].append(float(row["multiplier"]))
            if isinstance(row.get("probability"), (int, float)):
                bucket["probabilities"].append(float(row["probability"]))
            if row.get("model_trusted"):
                bucket["trusted"] += 1
    return buckets, rows, unreadable


def advisory_rows_iter(path=None):
    """Second streaming pass, for the whole-corpus histogram.

    Read separately from the bucketing pass on purpose: bucketing needs
    only the few keys above, and holding 83k decoded rows to compute a
    histogram would trade a few hundred MB for no benefit.
    """
    target = Path(path or _advisory_path())
    if not target.exists():
        return
    with open(target, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def load_trades(path=None):
    target = Path(path or _journal_path())
    buckets = {}
    rows = 0
    unreadable = 0
    if not target.exists():
        return buckets, rows, unreadable
    with open(target, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                unreadable += 1
                continue
            rows += 1
            key = (row.get("strategy") or "<none>",
                   str(row.get("recommendation") or "<none>").upper())
            bucket = buckets.setdefault(key, {
                "trades": 0, "wins": 0, "pnl": 0.0,
            })
            bucket["trades"] += 1
            if str(row.get("outcome") or "").upper() == "WIN":
                bucket["wins"] += 1
            value = row.get("realized_pnl")
            if isinstance(value, (int, float)):
                bucket["pnl"] += float(value)
    return buckets, rows, unreadable


def _mean(values):
    return round(sum(values) / len(values), 4) if values else None


def _verdict_stance(verdicts):
    """One stance for the bucket, from its dominant verdict.

    Returns None when no single verdict dominates, which is itself a
    finding: a bucket the model has no consistent opinion about cannot
    be scored for ordering.
    """
    if not verdicts:
        return None
    verdict, count = max(verdicts.items(), key=lambda kv: kv[1])
    total = sum(verdicts.values())
    # Strictly more than half. An exact tie is NOT an opinion: max()
    # picks one of two equally-frequent verdicts, and reading that as a
    # stance would manufacture a direction out of a coin flip.
    if count / total <= 0.5:
        return None
    if verdict in POSITIVE:
        return "positive"
    if verdict in NEGATIVE:
        return "negative"
    return None


def score(advisory_path=None, journal_path=None,
          min_trades=MIN_TRADES_PER_BUCKET):
    advisories, advisory_rows, advisory_bad = load_advisories(advisory_path)
    trades, trade_rows, trade_bad = load_trades(journal_path)

    buckets = []
    for key in sorted(set(advisories) | set(trades)):
        advice = advisories.get(key) or {
            "advisories": 0, "verdicts": {}, "multipliers": [],
            "probabilities": [], "trusted": 0,
        }
        trade = trades.get(key) or {"trades": 0, "wins": 0, "pnl": 0.0}
        stance = _verdict_stance(advice["verdicts"])
        win_rate = (
            round(trade["wins"] / trade["trades"], 4)
            if trade["trades"] else None
        )
        row = {
            "strategy": key[0],
            "side": key[1],
            "stance": stance,
            "advisories": advice["advisories"],
            "trades": trade["trades"],
            "wins": trade["wins"],
            "win_rate": win_rate,
            "total_pnl": round(trade["pnl"], 6),
            "mean_pnl": (
                round(trade["pnl"] / trade["trades"], 6)
                if trade["trades"] else None
            ),
            "mean_multiplier": _mean(advice["multipliers"]),
            "mean_probability": _mean(advice["probabilities"]),
            "trusted_rate": (
                round(advice["trusted"] / advice["advisories"], 4)
                if advice["advisories"] else None
            ),
            "verdicts": advice["verdicts"],
            "scorable": trade["trades"] >= min_trades and stance is not None,
        }
        if row["scorable"]:
            if stance == "positive" and row["mean_pnl"] is not None:
                row["consistent"] = row["mean_pnl"] > 0
            elif stance == "negative" and row["mean_pnl"] is not None:
                row["consistent"] = row["mean_pnl"] <= 0
            else:
                row["consistent"] = None
        buckets.append(row)

    scorable = [b for b in buckets if b["scorable"]]
    positive = [b for b in scorable if b["stance"] == "positive"]
    negative = [b for b in scorable if b["stance"] == "negative"]

    # The ordering test: does the model separate winners from losers?
    # A mean-of-means across buckets with wildly different trade counts
    # is dominated by the big ones, so each bucket contributes its own
    # mean and the count is reported alongside.
    verdict_text = "INCONCLUSIVE"
    separation = None
    if positive and negative:
        pos_mean = _mean([b["mean_pnl"] for b in positive if b["mean_pnl"] is not None])
        neg_mean = _mean([b["mean_pnl"] for b in negative if b["mean_pnl"] is not None])
        if pos_mean is not None and neg_mean is not None:
            separation = round(pos_mean - neg_mean, 6)
            verdict_text = (
                "ORDERING HOLDS" if separation > 0 else "ORDERING INVERTED"
            )
    elif scorable:
        verdict_text = "NO SPREAD - every scorable bucket drew the same stance"

    consistent = [b for b in scorable if b.get("consistent") is not None]

    # What the model actually SAID, across every row. This is the most
    # important number the tool produces and it is easy to miss: a
    # bucket table full of dashes looks like a join problem, when the
    # real answer may be that the model never opined at all.
    histogram = {}
    never_multiplied = 0
    trusted = 0
    with_probability = 0
    for row in advisory_rows_iter(advisory_path):
        verdict = str(row.get("verdict") or "<none>")
        histogram[verdict] = histogram.get(verdict, 0) + 1
        multiplier = row.get("multiplier")
        if not isinstance(multiplier, (int, float)) or multiplier == 1.0:
            never_multiplied += 1
        if row.get("model_trusted"):
            trusted += 1
        if isinstance(row.get("probability"), (int, float)):
            with_probability += 1

    never_advised = (
        advisory_rows > 0
        and never_multiplied == advisory_rows
        and trusted == 0
    )

    return {
        "verdict_histogram": histogram,
        "rows_with_a_multiplier_above_one": advisory_rows - never_multiplied,
        "rows_with_a_probability": with_probability,
        "never_advised": never_advised,
        "advisory_rows": advisory_rows,
        "advisory_unreadable": advisory_bad,
        "trade_rows": trade_rows,
        "trade_unreadable": trade_bad,
        "join": (
            "bucket-level on (strategy, side) -- the same basis "
            "advisor.VERDICT_BASES uses to form a verdict. NOT a "
            "per-trade attribution: no shared identifier exists."
        ),
        "min_trades": min_trades,
        "buckets": buckets,
        "scorable_buckets": len(scorable),
        "consistent_buckets": len(consistent),
        "positive_buckets": len(positive),
        "negative_buckets": len(negative),
        "separation": separation,
        "verdict": verdict_text,
        # Only ORDERING HOLDS is a pass. INVERTED is not a neutral
        # finding -- it means the buckets the model warned about made
        # MORE than the ones it endorsed, so acting on it would have
        # cost money. Exiting 0 for that would be the tool reporting
        # "fine" about evidence that the layer is harmful.
        "clean": verdict_text == "ORDERING HOLDS" and bool(consistent),
    }


def render(result):
    lines = [
        f"advisories  {result['advisory_rows']} rows "
        f"({result['advisory_unreadable']} unreadable)",
        f"  what it SAID: " + ", ".join(
            f"{name}={count}" for name, count in sorted(
                result.get("verdict_histogram", {}).items(),
                key=lambda kv: -kv[1],
            )
        ) if result.get("verdict_histogram") else "  what it SAID: (none)",
        f"  rows that moved a multiplier: "
        f"{result.get('rows_with_a_multiplier_above_one', 0)}"
        f"   rows with a probability: {result.get('rows_with_a_probability', 0)}",
        f"trades      {result['trade_rows']} rows "
        f"({result['trade_unreadable']} unreadable)",
        f"join        {result['join']}",
        "",
        f"  {'strategy':<28} {'side':<5} {'stance':<9} {'adv':>6} "
        f"{'trades':>7} {'win%':>7} {'mean_pnl':>11} {'mult':>6} "
        f"{'scorable':>9}",
    ]
    for row in result["buckets"]:
        if not row["advisories"] and not row["trades"]:
            continue
        win = "--" if row["win_rate"] is None else f"{row['win_rate']*100:.1f}"
        pnl = "--" if row["mean_pnl"] is None else f"{row['mean_pnl']:.4f}"
        mult = "--" if row["mean_multiplier"] is None else f"{row['mean_multiplier']:.2f}"
        lines.append(
            f"  {row['strategy'][:27]:<28} {row['side'][:4]:<5} "
            f"{str(row['stance'] or '-'):<9} {row['advisories']:>6} "
            f"{row['trades']:>7} {win:>7} {pnl:>11} {mult:>6} "
            f"{'yes' if row['scorable'] else 'no':>9}"
        )
    lines.append("")
    lines.append(f"  scorable buckets   {result['scorable_buckets']} "
                 f"(need >= {result['min_trades']} trades AND a dominant verdict)")
    lines.append(f"  positive / negative {result['positive_buckets']} / "
                 f"{result['negative_buckets']}")
    if result["separation"] is not None:
        lines.append(f"  mean_pnl separation {result['separation']:+.4f} "
                     "(positive-stance buckets minus negative-stance)")
    lines.append("")
    if result.get("never_advised"):
        lines.append(
            "  THE MODEL HAS NEVER ADVISED. Every row carries "
            "multiplier=1.0 and model_trusted=false, so nothing the ML "
            "layer has done could have changed a decision. This is not a "
            "scoring failure -- there was nothing to score."
        )
    lines.append(f"  VERDICT: {result['verdict']}")
    if result["verdict"] == "INCONCLUSIVE":
        lines.append(
            "  Not enough evidence to say whether the advice was worth "
            "anything. That is a FAILURE of evidence, not a pass."
        )
    lines.append(
        "  NOTE: mean_pnl is size-confounded -- the journal carries no "
        "quantity, so R per trade cannot be derived."
    )
    return "\n".join(lines)


def main(argv=None):
    from core.revision_lock import revision_lock

    lock = revision_lock("advisory_score")
    lock.start()
    parser = argparse.ArgumentParser(
        description="Score recorded advisories against realised trades.",
    )
    parser.add_argument("--advisories", default=None)
    parser.add_argument("--journal", default=None)
    parser.add_argument("--min-trades", type=int,
                        default=MIN_TRADES_PER_BUCKET)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = score(
            advisory_path=args.advisories,
            journal_path=args.journal,
            min_trades=args.min_trades,
        )
    except OSError as error:
        print(f"advisory_score: {error}")
        return 2

    if args.json:
        # --json must stay parseable by whatever consumes it, so the
        # verdict rides INSIDE the document rather than after it.
        result = dict(result)
        result["revision"] = lock.finish()
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
    else:
        print(render(result))
        # The verdict below ("does the ML multiplier earn its place")
        # is a claim about code that was running while it was computed.
        for line in lock.report():
            print(line)
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
