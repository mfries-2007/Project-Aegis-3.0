# XRP exit-model verdict — managed (tuned) vs binary, 2026-10-10

> **THIRD PARAMETER SET (2026-10-10 ~21:50): still loses — the verdict
> stands, now with the repaired ExitPolicy itself as evidence.** After
> the fee-wall floor and the geometry-anchored R trail landed in
> `decision/exit_policy.py` (the two defects this verdict named), both
> XRP legs were re-run managed (`AEGIS_TRAIL_R_MULT=1.5`,
> `AEGIS_BREAKEVEN_AT_R=1.5`, single target — scheduled task
> `AEGIS_XRP_ManagedAB`, archived as `*_managed_ranchor_2026-10-10.json`):
>
> | metric | binary (today) | managed R-anchor | change |
> |---|---|---|---|
> | SWING net | +46.48 | +8.34 | −38.14 |
> | SWING PF | 1.8133 | 1.1785 | −0.6348 |
> | SWING fee share % | 19.05 | 62.04 | +42.99 |
> | SWING win rate % | 48.57 | 67.86 | +19.29 |
> | SCALP net | +1.99 | −27.70 | −29.69 |
> | SCALP PF | 1.0256 | 0.5504 | −0.4752 |
> | SCALP fee share % | 90.34 | 367.61 | +277.27 |
> | SCALP win rate % | 34.09 | 52.46 | +18.37 |
>
> The floor fixed the per-trade pathology (fee/trade better on both
> legs) but the managed model still turns more often, gives back more
> of every winner than it locks, and loses decisively on net and PF on
> both legs — third parameter set, same direction. SCALP expectancy CI
> is entirely ≤0 (P(≤0)=0.9862); SWING's straddles zero (+0.149,
> CI −0.36..+0.63). **`AEGIS_EXIT_MODEL=binary` stays; venue-side
> trailing stays off.** Commodity caveat carried forward: the A/B
> compares datasets whose hash and code fingerprint moved (both runs
> recorded by `tools/xrp_ab_report.py`), and the managed legs ran
> under CPU contention (28–54% cpu chunks). One useful signal inside
> the loss: XRP Momentum on SWING again the best cell (25t, WR 76%,
> PF 1.78, +11.91) — consistent with the earlier +14.58 SWING reading.

## PRE-REGISTERED NEXT CANDIDATE — trailing take-profit (registered 2026-10-10 late, BEFORE any run)

The operator asked for an engine-trailing evidence pass against the
binary baseline. Two things made a naive re-run pointless, and one
variant remains genuinely unmeasured:

1. The pass as literally worded (`AEGIS_EXIT_MODEL=managed` vs binary,
   same gate) **already ran this morning** with the repaired ExitPolicy
   — the `_managed_ranchor_2026-10-10.json` artifacts above — and the
   gate fired NO on both legs. Re-running identical code on identical
data would measure nothing; the backtest path has not changed since.
2. What has NEVER been measured: **the engine's managed model has no
   trailing take-profit**. `decision/exit_policy.py` trails the stop
   only — `take_profit` is a static hit level — and
   `adaptive_trailing.trail_take_profit` is not called anywhere in
   `backtesting/`. The operator's actual product ask ("trailing stop AND
   trailing take-profit") is therefore half-untested in the engine.

**Candidate (to be wired first):** `AEGIS_EXIT_MODEL=managed` extended
with tick-anchored TP trailing from
`decision/risk/adaptive_trailing.trail_take_profit`: original TP until
+1.5R, then the target ratchets toward price and is never lowered.
Backtest anchoring rule (fixed here so the run cannot choose it): the
TP is re-anchored on each bar's CLOSE, and a bar that gapped through
the trailing TP fills at the TP level (no optimistic fills).

**Gate (fixed now, before the run — same shape as the managed A/B):**
on the SCALP leg, the candidate replaces binary ONLY IF net is higher
AND profit factor is higher AND fee share of move is lower AND max
 drawdown is not higher AND n ≥ 30 AND `xrp_ab_report` comparability
is green; SWING must not regress (net not lower by more than 20%).
Anything else: `AEGIS_EXIT_MODEL=binary` stays, managed stays off, no
parameter tweaks after seeing the result. After this candidate, the
engine-trailing question is CLOSED for the 30d/1m window (three
stop-trail sets plus this TP variant) unless the tape or instrument
changes.

**Run mechanics when wired:** preserve `*_latest.json` first, archive
the candidate as `*_managed_tptrail_<date>.json`, run the SCALP leg as
a one-shot scheduled task under the engine lock AFTER the 02:00 sweep,
report via `tools/xrp_ab_report.py` against the restored binary
baseline.

**Question asked:** run the XRP SWING leg with the same tuned managed
exits and report fee share, PF and drawdown against the binary baseline —
i.e. is there evidence to enable the venue-side trailing stop?

**Answer: no. Keep `AEGIS_EXIT_MODEL=binary` (the default).** The tuned
managed exits are worse than binary on **both** XRP legs, by a margin
that is not a tuning artefact: PF 2.13 → 0.24 on SWING, and the fee share
of move goes 16.0% → 117.5%.

## How it was run

| | SWING | SCALP |
|---|---|---|
| window | 30d, 1m, 43,201 candles | same |
| candidate | `XRPUSD_SWING_managed_tuned_2026-10-10.json` | `XRPUSD_SCALP_managed_tuned_2026-10-10.json` |
| candidate parameters | `AEGIS_TRAIL_ATR_MULT=3.0`, `AEGIS_BREAKEVEN_AT_R=1.5`, `AEGIS_PARTIAL_FRACTIONS=1.0` | same |
| baseline | `XRPUSD_SWING_binary_2026-10-09.json` | `XRPUSD_SCALP_binary_2026-10-09.json` |
| runner | `backtesting.backtest_launcher.launch_xrp_swing_1m_30d` via scheduled task | `launch_xrp_scalp_1m_30d` |
| report tool | `tools/xrp_ab_report.py` (`backtest_output/xrp_swing_managed_vs_binary.txt`) | `tools/xrp_nightly_sweep.py --report-only` |

The candidate SWING leg ran as the scheduled task `AEGIS_XRP_TunedSwing`
at 00:45–00:54 local on 2026-10-10 (exit 0); its export was preserved
under the `_managed_tuned_` name before the nightly sweep could overwrite
`..._latest.json`.

## SWING — the headline

| metric | binary | tuned managed | change |
|---|---|---|---|
| trades | 27 | 46 | +19 |
| win rate % | 51.85 | 19.57 | **−32.28** |
| profit factor | 2.1261 | 0.2384 | **−1.8877** |
| net | +42.4597 | −18.5658 | **−61.0255** |
| gross | +50.8091 | −8.5151 | −59.3242 |
| fees | 8.1083 | 10.0036 | +1.8953 |
| fee share of move % | 15.96 | 117.48 | **+101.52** |
| max drawdown | 13.0758 | 18.5658 | **+5.49** |
| expectancy | +1.5726 | −0.4036 | −1.9762 |
| turnover x | 137.43 | 169.55 | +32.12 |

Expectancy 95% CI on the candidate: **−0.5971 .. −0.1923**, P(expectancy
≤ 0) = 0.9999 — the sample shows no edge at all. Per strategy: XRP
Momentum 26 trades, WR 23.1%, PF 0.31, −9.87; XRP Order Block 20 trades,
WR 15.0%, PF 0.14, −8.70.

## SCALP — the same direction

| metric | binary | tuned managed | change |
|---|---|---|---|
| trades | 66 | 41 | −25 |
| win rate % | 31.82 | 17.07 | −14.75 |
| profit factor | 1.051 | 0.2301 | −0.8209 |
| net | +6.4077 | −22.1197 | −28.5274 |
| fee share of move % | 81.18 | 162.31 | +81.13 |
| max drawdown | 47.7217 | 22.1197 | −25.60 |

The SCALP baseline already fails the repo's own 25% fee-share gate
(`docs/PREMORTEM_XRP_REAL_MONEY_2026_10_08.md` A5) at 81.18%; the managed
variant doubles it. Note the one metric that moves the right way — max
drawdown — is smaller *because the strategy stops making money*: 41
trades at PF 0.23 cannot produce a large drawdown.

## Why this is not "trailing is bad"

Two distinct things share the word *trailing*, and this test only speaks
to one of them:

- **The backtest exit model** (`AEGIS_EXIT_MODEL=managed`,
  `decision/exit_policy.py`): trailing + break-even + partial ladder
  evaluated candle by candle. **That is what failed here.**
- **The live tick-level trailing stop** (`decision/risk/adaptive_trailing.py`):
  sizes a trailing stop from balance, margin and liquidation distance for
  an already-open position. It is exercised in paper/demo, not by this
  A/B, and this result does not indict it.

The earlier managed run with the *default* parameters was worse still
(119 trades, −41.45 net, PF 0.28 — recorded in `decision/exit_policy.py`).
The tuned set (3.0 ATR trail, 1.5R break-even, single target) was the
best-behaved managed configuration tried, and it still loses to SL/TP
with no machinery. Two parameter sets, same conclusion.

## Limitations, stated plainly

1. **Not strictly like-for-like.** `tools/xrp_ab_report.py` flags two
   mismatches: the dataset hash differs (the 1m archive grew between the
   two runs — same 43,201-candle window length, a slightly shifted tape)
   and the code fingerprint differs (working-tree edits between the runs).
   Neither can explain a PF collapse of 2.13 → 0.24 or a fee share of
   117%; both are recorded so nobody reads these numbers as a controlled
   experiment.
2. **One window.** 30 days, one instrument, 46 trades. The *direction* is
   consistent across two legs, two exit-parameter sets and two tape
   samples; the *magnitudes* should not be treated as stable.
3. **The maintenance-margin rate is still a default**, not a verified
   Delta tier (`decision/risk/liquidation.py`), which matters for the
   entry-guard arithmetic that landed in the same session.

## What this changes

- `AEGIS_EXIT_MODEL` stays `binary` (already the default — the guard in
  `decision/exit_policy.py` exists precisely so this cannot be flipped
  silently on the strength of one flattering run).
- The venue-side trailing stop stays **off**; there is no evidence that
  beats SL/TP on XRP, and two parameter sets' worth of evidence against.
- The managed code path is not deleted: it is measured, off by default,
  and re-runnable in one env vars' worth of effort — which is what makes
  this verdict falsifiable rather than a memory.
- The repeatable version of this comparison now runs nightly
  (`AEGIS_XRPSweep`, `tools/xrp_nightly_sweep.py`), so the next managed
  experiment is compared against the previous sweep as well as against
  binary, automatically.
