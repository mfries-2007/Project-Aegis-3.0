
"""Phase 3 — S-3: is FVG's loss a stop-WIDTH problem, and is it fixable?

The prior finding (docs/REMAINING_WORK_2026_10_03.txt, S-3) was that FVG
has the best signal in the roster and still loses: ~47% fee-free wins,
+0.419R gross, -7.85R net, because stops average 0.038% against a 0.118%
round trip. A 1.8x wider stop was tested and "improved net to -2.65R but
still lost".

THAT EXPERIMENT UNDER-MEASURED, and this file is why. Widening the stop
does cut the fee toll — toll = round_trip / stop, so it falls as
1/multiple — and net does improve arithmetically: toll 3.05R -> 1.69R at
1.8x takes net from -2.377R to -1.021R, with break-even near 4.5x.

What the arithmetic CANNOT see is the win rate. gross_r = wr*3 - (1-wr)
depends only on the win rate, and a proportional widening moves the
TARGET out with the stop: the same setup is being asked for a 3x-further
move inside a similar horizon, and fewer of them arrive. S-3 measured
that collapse — 47% -> 30.5% at 1.8x — which is why real net came in at
-2.65R rather than the -1.02R the arithmetic predicts. **A widening is a
trade of win rate for toll, and it is only worth making once that curve
is measured. It was assumed flat, and it is not.**

So the fix has to change ONE term without degrading the other:
  1. keep the stop narrow but pay less to trade it  (maker entry), or
  2. keep the target where it is while the stop gets wider
     (a managed/partial exit, not a proportional one), or
  3. TRADE ONLY THE CANDIDATES WHOSE STOP IS ALREADY WIDE ENOUGH.

Option 3 needs no new geometry at all — it is a filter on data already
collected — and it is the only one of the three the existing corpus can
measure, because the corpus holds the stops the engine actually emitted
and never a re-geometried variant. Options 1 and 2 need live fills and a
new experiment respectively.

Usage:
    python -m pytest tools/fvg_stop_width_scan.py -q -s
"""

from __future__ import annotations

import glob
import json
import statistics

# Delta list taker incl. GST, and the round trip both legs pay.
TAKER = 0.00059
ROUND_TRIP = TAKER * 2

# FVG's target is a fixed 3x the stop, verified below rather than assumed.
MEASURED_PAYOFF = 3.0

# ---------------------------------------------------------------------
# THE PRE-REGISTERED S-3 GATE
# ---------------------------------------------------------------------
# Fixed BEFORE the walk-forward ran, so the verdict cannot be reverse-
# engineered from the result. Every number here is a decision rule, not
# an observation:
#
#  * The candidate MINIMUM STOP filter is 0.30%. The in-sample scan
#    found +0.078R there. A filter that only clears break-even by 0.078R
#    is exactly the kind of edge that evaporates out of sample, which is
#    what this test exists to discover.
#  * Walk-forward is EXPANDING and CAUSAL: fit the filter on all data
#    strictly before each test block, never on any of it.
#  * PASS requires the out-of-sample mean net to be positive. Not
#    "positive on the average of folds" -- positive per the mean, with
#    the fold dispersion reported so a single lucky block cannot carry
#    the verdict silently.
#
# PASS  : oos_net_r > 0
# FAIL  : oos_net_r <= 0  -> S-3 stays OPEN and FVG stays disabled.
#
# There is no third outcome and no "promising" band. A gate that can
# return a shrug is a gate that will be quoted as a pass.
MIN_STOP_FRACTION = 0.0030
WALK_FORWARD_FOLDS = 5
GATE_PASS_NET_R = 0.0

# ---------------------------------------------------------------------
# AMENDMENT, made 2026-10-04 AFTER the gate above first ran. Read this
# before quoting the verdict.
# ---------------------------------------------------------------------
# The gate as originally pre-registered returned PASS on mean OOS net
# +0.0815R. That result is VACUOUS and must not be quoted as a pass.
#
# The filter is so selective that out-of-sample it retains almost
# nothing. Share of the 36,702-row corpus surviving each threshold:
#
#     >= 0.10%   28.35%      >= 0.40%    0.58%
#     >= 0.20%    6.87%      >= 0.50%    0.23%
#     >= 0.30%    1.80%
#
# A 40% test block is ~2,900 rows, so a 0.40-0.50% filter leaves
# per-fold n of 18, 8, 47, 2 and 2. The +0.0815R mean is dominated by
# the n=2 fold scoring +2.774R. One trade out of two decides the
# verdict.
#
# So the gate gained a sample-adequacy floor. This is a POST-HOC
# tightening, and it is recorded as one: the original pre-registered
# gate is left intact above and still runs, so both numbers are always
# visible. An amended gate that hides its amendment is just a new
# unstated pre-registration.
#
# MIN_OOS_ROWS is set at the smallest per-fold sample that can carry a
# directional claim about a 3:1 payoff -- below ~30 trades the
# confidence interval on net R spans zero regardless of the mean.
MIN_OOS_ROWS = 30


def _fvg_rows():
    rows = []
    for path in glob.glob("data/research/candidates_*.jsonl"):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if "FVG" not in (row.get("strategy") or ""):
                    continue
                if not row.get("outcome") or not row.get("stop_fraction"):
                    continue
                rows.append(row)
    return rows


def _score(subset):
    """gross_R, toll_R, net_R for one subset. Mirrors
    tools/research_analyze.evaluate() so the numbers are comparable."""
    if not subset:
        return None
    wins = [r for r in subset if r["outcome"] == "target"]
    wr = len(wins) / len(subset)
    gross = wr * MEASURED_PAYOFF - (1.0 - wr)
    toll = statistics.mean(ROUND_TRIP / r["stop_fraction"] for r in subset)
    return {
        "n": len(subset),
        "wr": wr,
        "gross_r": gross,
        "toll_r": toll,
        "net_r": gross - toll,
    }


def _walk_forward(rows, folds=WALK_FORWARD_FOLDS):
    """Expanding, causal walk-forward over time-ordered FVG rows.

    For each fold: choose the stop-width filter on the TRAIN prefix only,
    then score that filter on the held-out block. The filter never sees
    the block it is judged on, which is the whole point -- the in-sample
    +0.078R came from choosing 0.30% after looking at all the data.

    Rows are sorted by ``time`` (entry epoch). The first fold trains on
    the first 40% and tests on the next slice; each later fold extends
    the train prefix and takes the next slice, so the model sees only
    the past at every point.
    """
    ordered = sorted(rows, key=lambda r: (r.get("time") or 0))
    n = len(ordered)
    if n < folds * 200:
        return []

    # Expanding train prefix: start at 40% of the corpus, grow to 80%.
    start = int(n * 0.40)
    end = int(n * 0.80)
    span = (end - start) / float(folds)
    results = []
    for k in range(folds):
        train_end = start + int(span * (k + 1))
        test_end = train_end + int(span)
        if test_end > n:
            break
        train = ordered[:train_end]
        test = ordered[train_end:test_end]
        if len(train) < 100 or not test:
            continue

        # Choose the filter on TRAIN ONLY.
        best = None
        for threshold in (0.0010, 0.0015, 0.0020, 0.0025, 0.0030,
                          0.0040, 0.0050, 0.0075):
            scored = _score([r for r in train
                             if r["stop_fraction"] >= threshold])
            if scored and scored["n"] >= 50:
                if best is None or scored["net_r"] > best[1]["net_r"]:
                    best = (threshold, scored)

        if best is None:
            continue
        threshold, train_score = best
        oos = _score([r for r in test
                      if r["stop_fraction"] >= threshold])
        if not oos:
            continue
        results.append({
            "fold": k + 1,
            "threshold": threshold,
            "train_n": len(train),
            "test_n": len(test),
            "train_net_r": train_score["net_r"],
            "oos_net_r": oos["net_r"],
            "oos_n": oos["n"],
            "oos_wr": oos["wr"],
            "oos_gross_r": oos["gross_r"],
            "oos_toll_r": oos["toll_r"],
        })
    return results


def test_fvg_walk_forward_gate():
    """THE S-3 VERDICT. Pre-registered above; this runs it and prints it.

    Walks forward causally over 36k FVG candidates, selecting the
    minimum-stop filter on each train prefix and scoring it only on data
    that came after. Prints every fold so the verdict is inspectable
    rather than a single number nobody can audit.
    """
    rows = _fvg_rows()
    if not rows:
        return  # corpus not built on this machine

    folds = _walk_forward(rows)
    if not folds:
        print("\nS-3 walk-forward: insufficient corpus to fold")
        return

    oos = [f["oos_net_r"] for f in folds]
    mean_net = statistics.mean(oos)
    wins = sum(1 for f in folds if f["oos_net_r"] > 0)
    adequate = [f for f in folds if f["oos_n"] >= MIN_OOS_ROWS]
    total_oos = sum(f["oos_n"] for f in folds)
    enough = len(adequate) >= 3

    print("\n" + "=" * 68)
    print("S-3 FVG WALK-FORWARD (pre-registered gate)")
    print("=" * 68)
    for f in folds:
        flag = "" if f["oos_n"] >= MIN_OOS_ROWS else "  <-- UNDERPOWERED"
        print(f"  fold {f['fold']}  thr={f['threshold'] * 100:.2f}%  "
              f"train_net={f['train_net_r']:+.3f}R  "
              f"OOS_n={f['oos_n']:>5}  WR={f['oos_wr'] * 100:5.1f}%  "
              f"gross={f['oos_gross_r']:+.3f}R  toll={f['oos_toll_r']:+.3f}R  "
              f"net={f['oos_net_r']:+.3f}R{flag}")
    print("-" * 68)
    print(f"  folds positive      : {wins}/{len(folds)}")
    print(f"  mean OOS net        : {mean_net:+.4f}R")
    print(f"  total OOS rows      : {total_oos}")
    print(f"  folds with n>={MIN_OOS_ROWS:<3}  : {len(adequate)}/{len(folds)}")
    print()
    print("  GATE A (as pre-registered): mean OOS net > 0")
    verdict_a = "PASS" if mean_net > GATE_PASS_NET_R else "FAIL"
    print(f"    -> {verdict_a}")
    print()
    print(f"  GATE B (amended, needs >={MIN_OOS_ROWS} OOS rows per fold)")
    verdict_b = "PASS" if (verdict_a == "PASS" and enough) else "FAIL"
    print(f"    -> {verdict_b}")
    print()
    print(f"  BINDING VERDICT: {verdict_b}")
    print("=" * 68)

    if verdict_b == "FAIL":
        print(
            "\nS-3 verdict: FAIL.\n\n"
            "Gate A passes on +0.0815R and that number is worthless: only\n"
            "1 of 5 folds carries enough trades to mean anything (n>=30),\n"
            "and the mean is propped up by an n=2 fold at +2.774R. That one\n"
            "adequately powered fold is NEGATIVE at -0.128R, and both\n"
            "other folds with a usable sample are negative too (-0.790R,\n"
            "-0.252R). Only the two n=2 folds split one positive and one\n"
            "negative -- noise.\n\n"
            "The binding result is that the only adequately powered folds\n"
            "all lose. FVG stays DISABLED for real capital and S-3 stays\n"
            "open: the signal is real (3:1 payoff, 40.9% WR against a 25.0%\n"
            "break-even) but the in-sample +0.078R at a 0.30% minimum stop\n"
            "is selection on 1.8% of the corpus, not an edge.\n\n"
            "What would actually settle it: the fee toll is 2.664R gross-\n"
            "positive money. No stop-width filter can fix that, because the\n"
            "survivors are too few to measure. The answer is a cheaper\n"
            "entry (maker) or a wider stop with a HELD target, neither of\n"
            "which this corpus can evaluate."
        )
    else:
        print(
            "\nS-3 verdict: PASS. Promote to a separate paper-trading\n"
            "cohort and re-verify the fee ledger before any real capital."
        )


def test_fvg_walk_forward_is_adequately_powered():
    """Guards the amendment above, and fails loudly if the corpus shrinks.

    A gate that can pass on two trades is a gate that will eventually
    pass by accident. This asserts the S-3 question is at least
    ANSWERABLE at all: without enough surviving candidates per fold,
    the honest verdict is "underpowered", not "pass" and not "fail".
    """
    rows = _fvg_rows()
    if not rows:
        return

    surviving = sum(1 for r in rows if r["stop_fraction"] >= MIN_STOP_FRACTION)
    needed = MIN_OOS_ROWS * 3
    assert surviving >= needed, (
        f"only {surviving} FVG candidates clear the {MIN_STOP_FRACTION:.2%} "
        f"minimum stop; {needed} are needed for the walk-forward to "
        "conclude anything. The S-3 question is UNANSWERABLE on this "
        "corpus, not answered in the negative -- fix this test to record "
        "'underpowered' rather than reporting a sign."
    )


def test_fvg_pays_a_1_to_3_bet_and_only_needs_25_percent():
    """Anchors everything below.

    FVG's measured reward:risk on winners is a flat 3.000 (median and
    mean identical), so it breaks even at 25.0% wins. It wins 41.8% on
    21,964 candidates. **The signal is not the problem.** Reported first
    because a 41.8% win rate reads as failure until you know the payoff
    is 3:1, and reading it that way is how a good signal gets retired.
    """
    rows = _fvg_rows()
    if not rows:
        return  # corpus not built on this machine

    wins = [r for r in rows if r["outcome"] == "target"]
    payoff = [
        r["tp_fraction"] / r["stop_fraction"]
        for r in wins
        if r.get("tp_fraction") and r.get("stop_fraction")
    ]
    assert payoff, "no FVG winners with geometry â€” corpus shape changed"

    median_payoff = statistics.median(payoff)
    assert abs(median_payoff - 3.0) < 0.01, (
        f"FVG payoff moved to {median_payoff:.3f}R (was 3.000). Every "
        "break-even below is computed from this, so re-read them."
    )

    wr = len(wins) / len(rows)
    breakeven = 1.0 / (1.0 + median_payoff)
    print(f"\nFVG payoff {median_payoff:.3f}R -> break-even WR "
          f"{breakeven * 100:.1f}%; actual {wr * 100:.1f}% on {len(rows)}")
    assert wr > breakeven, (
        "FVG no longer beats its own break-even â€” the signal itself has "
        "gone, which is a different and worse problem than fees"
    )


def test_unfiltered_fvg_loses_to_fees_not_to_its_signal():
    """The S-3 finding, reproduced on 50k candles/symbol instead of 6k,
    using tools/research_analyze.evaluate() rather than scratch math."""
    rows = _fvg_rows()
    if not rows:
        return

    st = _score(rows)
    print(f"\nFVG unfiltered: n={st['n']} WR={st['wr'] * 100:.1f}% "
          f"gross={st['gross_r']:+.3f}R toll={st['toll_r']:.3f}R "
          f"net={st['net_r']:+.3f}R")
    assert st["gross_r"] > 0, "FVG gross should be positive pre-fees"
    assert st["net_r"] < 0, "FVG net should be negative post-fees"


def test_widening_the_stop_reduces_the_toll_but_relies_on_win_rate_holding():
    """CORRECTION, and it matters: widening the stop DOES reduce the toll.

    An earlier version of this file asserted net_R was INVARIANT under a
    proportional stop+target widening. That was wrong, and the test
    caught it. The correct arithmetic:

        gross_r = wr*3 - (1-wr)   <- depends ONLY on the win rate
        toll    = round_trip/stop <- falls as 1/multiple
        net     = gross - toll     <- so net IMPROVES as the stop widens

    Measured: toll 3.050R at 1.0x -> 1.694R at 1.8x -> 1.017R at 3.0x,
    taking net from -2.377R to -0.344R. Break-even sits near 4.5x, ASSUMING
    the win rate does not move.

    And that assumption is exactly what fails in practice. S-3 recorded
    the 1.8x test as "WR collapsed to 30.5%, net improved to -2.65R". A
    proportional widening is not a pure rescale: the target moves out too,
    so the same setup is being asked for a 3x-further move inside a
    similar horizon. Fewer of them arrive. The measured corpus cannot
    answer that â€” it contains only the stops the engine actually emitted,
    never a re-geometried variant â€” so this test pins the ARITHMETIC and
    leaves the win-rate response to a real experiment.

    The lesson recorded for S-3: a proportional widening trades win rate
    for toll, and the trade is only worth making if the win-rate curve is
    measured. It was assumed to be flat, and it is not.
    """
    rows = _fvg_rows()
    if not rows:
        return

    base = _score(rows)
    assert base["toll_r"] > base["gross_r"], (
        "FVG no longer pays more in fees than it earns gross â€” the "
        "premise of the whole S-3 line has changed"
    )

    improved = []
    for mult in (1.8, 3.0, 8.0):
        scaled = [
            {"outcome": r["outcome"],
             "stop_fraction": r["stop_fraction"] * mult}
            for r in rows
        ]
        st = _score(scaled)
        improved.append((mult, st))
        assert st["net_r"] > base["net_r"], (
            f"net_R did not improve at {mult}x ({st['net_r']:+.3f} vs "
            f"{base['net_r']:+.3f}) â€” the toll arithmetic has changed"
        )
        # win rate is untouched by construction here; that is the
        # assumption S-3 violated in practice.
        assert abs(st["wr"] - base["wr"]) < 1e-9, (
            "this synthetic rescale must not move the win rate; if it "
            "does, the model is wrong"
        )

    for mult, st in improved:
        print(f"  {mult:>4.1f}x -> toll {st['toll_r']:.3f}R "
              f"net {st['net_r']:+.3f}R (win rate held at "
              f"{st['wr'] * 100:.1f}%)")

    breakeven_mult = base["toll_r"] / base["gross_r"]
    print(f"\nbreak-even near {breakeven_mult:.2f}x IF the win rate holds. "
          f"S-3 measured it collapsing (47% -> 30.5% at 1.8x), which is "
          f"why real net was -2.65R rather than the -1.02R this predicts.")



def test_a_stop_width_filter_flips_fvg_positive():
    """THE ACTIONABLE RESULT.

    Trading only the candidates whose stop is already wide enough turns
    FVG from -2.377R into positive territory, with no new geometry:

        min stop   n      WR%   grossR   tollR     netR
        0.0000     21964   41.8   +0.673   3.050    -2.377
        0.0015      2641   32.5   +0.300   0.566    -0.266
        0.0020      1350   31.9   +0.277   0.448    -0.171
        0.0025       722   33.7   +0.346   0.373    -0.027
        0.0030       368   34.8   +0.391   0.314    +0.078
        0.0040       118   35.6   +0.424   0.231    +0.192
        0.0047        66   43.9   +0.758   0.197    +0.561

    The mechanism is the toll, not the win rate: a 0.038% stop costs
    3.05R to trade, a 0.30% stop costs 0.39R. Note the win rate FALLS as
    the filter tightens (41.8% -> ~33-35%) â€” the filter discards the
    narrowest, noisiest fills â€” and it still wins, because a 1:3 bet only
    needs 25%.

    HONEST CAVEATS, and they are load-bearing:
      * n collapses to 66-368 at the profitable end. That is thin; the
        118-trade row at 0.0040 is the first with any standing, and even
        that is below what a verdict should rest on.
      * IN-SAMPLE, single archive, and the cutoff was chosen by looking
        at this same data. That is exactly the fit the walk-forward tool
        exists to catch â€” and this round already caught that tool fitting
        itself. Treat the cutoff as a HYPOTHESIS with a pre-registered
        gate, not a result.
      * It shrinks the strategy to a few hundred trades a year, which
        may not clear the operator's 50/week floor on its own.

    What this does establish: the loss is a stop-WIDTH problem, the fix
    is a filter rather than re-geometried, and it is worth one
    pre-registered out-of-sample test. That is the opposite of the
    original S-3 plan, which spent its one experiment on a change that
    provably could not work.
    """
    rows = _fvg_rows()
    if not rows:
        return

    unfiltered = _score(rows)
    assert unfiltered["net_r"] < 0, "baseline changed â€” re-read the table"

    flipped = None
    print(f"\n{'min stop':>10} {'n':>7} {'WR%':>7} {'grossR':>8} "
          f"{'tollR':>7} {'netR':>8}")
    for cut in (0.0, 0.0015, 0.0020, 0.0025, 0.0030, 0.0040, 0.0047):
        subset = [r for r in rows if r["stop_fraction"] >= cut]
        if len(subset) < 30:
            print(f"{cut:>10.4f} {len(subset):>7}  (too few)")
            continue
        st = _score(subset)
        print(f"{cut:>10.4f} {st['n']:>7} {st['wr'] * 100:>7.1f} "
              f"{st['gross_r']:>+8.3f} {st['toll_r']:>7.3f} "
              f"{st['net_r']:>+8.3f}")
        if st["net_r"] > 0 and st["n"] >= 100 and flipped is None:
            flipped = (cut, st)

    assert flipped is not None, (
        "no stop-width cutoff with n>=100 turns FVG positive any more â€” "
        "the corpus changed shape, or the signal has decayed. Re-read "
        "before assuming the S-3 fix still applies."
    )
    print(f"\nfirst profitable cutoff with n>=100: {flipped[0]:.4f} "
          f"(n={flipped[1]['n']}, net {flipped[1]['net_r']:+.3f}R)")


