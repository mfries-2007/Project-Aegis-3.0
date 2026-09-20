# Round Loss Analysis — why the backtests bleed (2026-09-20)

Evidence from `tools/round_analysis.py` over the current round's exports
(`data/backtests/{SYMBOL}_{MODE}_latest.json`), plus the live heartbeats
while BTC swing ran.

## BTC swing (first launcher, completed 11:35)

- **561 trades, 21.75% win rate, net −50.06 on a 50.00 start (-100.1%)** —
  the account is blown. Gross was only **−3.26**; **fees were $46.80 =
  1436% of the gross loss**. The fee wall is not a scalp problem: at
  swing geometry (wider stops but still ~0.1–0.2% targets on a 0.118%
  round trip), fees still dominate the *entire* gross movement.
- Win rate is ~21.75% on both longs (343t) and shorts (218t) — this is
  not a one-directional trend miss, it is a strategy-quality problem on
  both sides, in all regimes the engine traded.
- Per-strategy ranking (avg R): Order Block 2t avgR −1.00, Pullback 8t
  avgR −0.125, Breakout 13t avgR +0.615 (best, only one above zero),
  ATR Squeeze 13t avgR −0.462, FVG 19t avgR −0.632. Nothing reaches the
  80% gate; nothing is statistically significant yet.

## BTC scalp (old-geometry snapshot, 2026-09-18)

- **8 trades, 12.5% win, net −1.305 on a 2.00 start (-65.3%).** Fees
  $0.722 = **123.7% of the gross move** — the textbook scalp fee wall.
  All 8 trades were long, 6 in TRANSITION regime, 7/8 stopped out.

## ETH exports

Not written yet at analysis time (BTC scalp → ETH scalp still running
or pending; ETH swing is next in the round). Re-run
`tools/round_analysis.py` after the round completes; the same four
exports refresh, and `AEGIS_RoundSummary` dumps the round to
`backtest_output\round_summary.txt`.

## Biggest contributors to losses (ranked by evidence)

1. **Fees > gross movement, at every frame** — 123.7% of gross on the
   old-geometry scalp, **1436%** on the swing. The scalps are worse in
   absolute % terms; the swing is worse in *volume* (561 trades). This
   is a cost structure, not a signal problem.
2. **Win rate is too low to pay the toll** — 21.75% (swing) and 12.5%
   (scalp) at ~2R targets means the expected value is negative before
   fees; fees make it deeply negative. The 80% target is ~58 points away
   from the best observed group.
3. **TRANSITION-regime entries** — 6 of the 8 old-geometry scalp losses
   fired there; the regime-multiplier dampener helps but does not gate.
4. **Long-only old-scalp skew** — 8/8 long, 0 short trades; the short
   side was never tested (the current swing's shorts lose at the same
   ~21% rate, so this is not a direction problem, but the scalp's
   one-sided sample is a data-quality issue).

## What changed today

- Scalp geometry re-anchored to 5m (2.2×ATR5m stop, 3R target) — the
  fee-share on ETH's archive drops from 142–217% to **18–26%**, and the
  25% gate is crossed at TP ≥ 1.5R. The next two scalp launchers in
  this round run the new geometry automatically; the old baseline is
  snapshotted at
  `data/backtests/BTCUSD_SCALP_baseline_old_geometry_2026-09-18.json`.
- **Not the fix, just the floor:** the redesign stops the bleed; the
  strategy layer still must supply an edge — the zero-fee random-entry
  baseline on 5m is only +0.23 at 3R, i.e. crude 5m persistence already
  favors the wider frame but is not yet a trade.
