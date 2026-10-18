# DOGE SWING 30d — proof the updated research-capture path runs on DOGE

Record of the run that closes the gap left by the XRP SWING 30d proof:
that proof showed the updated research-capture path can run to
completion and write a real, self-consistent export, but only on XRP.
This is the same proof on DOGE. It is evidence that the *path* works,
not that either leg has an edge.

## What was run

```
python -X utf8 -u -m backtesting.backtest_launcher.launch_doge_swing_1m_30d
```

Exit code **0**, wall clock **20:18–20:38 (≈20 min)** on 2026-10-13,
fingerprint **`f54c9a43+dirty@4f68a289`** (HEAD `f54c9a43` + working
tree).

The launcher is new ([launch_doge_swing_1m_30d.py](../backtesting/backtest_launcher/launch_doge_swing_1m_30d.py)),
and it exists because the pre-existing DOGE launcher is unusable as a
proof: [launch_doge_swing.py](../backtesting/backtest_launcher/launch_doge_swing.py)
loads all 140,976 saved 1m candles — 97.9 days — which is 25–60 minutes
of single-threaded engine time on this laptop and did not run to
completion in any attempt on 2026-10-13: the long attempt died around
the 45-minute mark and the short ones were refused outright with
`EngineBusy` while another engine held the machine lock. None produced a
new export.
The new launcher takes the trailing 30 days, exactly as
[launch_xrp_swing_1m_30d.py](../backtesting/backtest_launcher/launch_xrp_swing_1m_30d.py)
does, and shares the same walk-forward, research-capture and export
path.

Window: **2026-09-10 11:42 → 2026-10-10 11:42 UTC**, 43,201 1m candles
(the trailing 30 days of DOGE's own saved history). The XRP proof's
window was 2026-09-13 15:16 → 2026-10-13 15:16 UTC — same length, the
same 43,201 candles, but shifted ~3 days because DOGE's stored 1m file
ends earlier than XRP's. The two legs are the same window *length*, not
the same calendar period.

Cost model: `taker/taker`, resolved from the operator's environment
(no Scalper Offer), recorded in the export's `cost_model` block.

## Artefacts

| artefact | path |
| --- | --- |
| export (the deliverable) | **`data/backtests/DOGEUSD_SWING_30d_proof_2026_10_13.json`** — 81,552 bytes (moved here after the run; see the correction below) |
| round archive, identical bytes | `data/backtests/output/15 12-10-26 2112 to 2112/DOGEUSD_SWING_latest.json` |
| experiment registry claim | `data/backtests/experiments/da9ea71063cd4ab6b6d5fefb6cf90b91.json` |
| launcher's own tail summary | `backtest_output/doge_swing_1m_30d_summary.txt` — 3,755 bytes |
| full run log (stdout+stderr) | `backtest_output/doge_swing_1m_30d_stdout.log` — 6,588 bytes |
| dataset manifest | `candle_count` 43,201, `candle_hash` `51db43d0…`, `code_revision` `f54c9a43` |

The archive folder name is the *round's* folder, not a per-run
timestamp: `archive_export` writes into whatever `round_dir()` currently
points at, and the active round was begun 2026-10-12 21:12 and never
ended. The archived copy is byte-identical to the export (checked), but
its folder label does not identify this run.

### Correction: this launcher re-baselined the DOGE cell, and that was wrong

`save_run_export` defaults its destination to
`data/backtests/{symbol}_{mode}_latest.json`, so this 30-day run
**overwrote the DOGE SWING cell's canonical export** — a 140,976-candle
window, 82 trades. That file is not decoration: `tools/demo_autopilot`
re-reads it on every run (`_cell_export_positive`) to decide whether the
unattended demo autopilot may trade DOGE, so the overwrite did two things
it was never meant to do:

1. It changed a live safety decision — DOGE SWING was refused as
   `cell_not_measured_positive` (correctly, from the new negative reading).
2. It turned the test suite red:
   `tests/test_demo_autopilot.py::TestRoster::test_require_positive_excludes_unmeasured_cells`
   pins that DOGE SWING is admitted, and it failed.

Both were repaired by putting the cell back on its own window: the 30-day
artefact was moved to
`data/backtests/DOGEUSD_SWING_30d_proof_2026_10_13.json` and
`DOGEUSD_SWING_latest.json` was restored from the round archive's copy of
the **same cell and window** (140,976 candles, 82 trades, expectancy
+0.0721). The pre-run file itself (dated 2026-10-12, same window, reading
+0.1099) was overwritten and is **not recoverable** — the restored file is
the 2026-10-11 sibling of the same cell, not that exact artefact. With it
restored the cell is admitted again and the file's 31 tests pass.

A bounded-window proof run should therefore write to its own destination
rather than the cell's canonical path. Until that is wired, run this
launcher only when re-baselining DOGE SWING on a 30-day window is
intended.

### The sign is window-dependent (new measurement)

Same cell, same mode, same cost model, two windows:

| window | candles | trades | expectancy | OOS folds positive |
| --- | --- | --- | --- | --- |
| 140,976 (97.9 d) | restored export | 82 | **+0.0721** | — |
| 43,201 (30 d) | this run | 30 | **−0.1459** | 0/3 |

This is the third independent sighting of DOGE sign instability, which
`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` Gate 3.5 makes
a blocker for admitting DOGE to capital.

## What the run produced

```
total_trades = 30        wins = 6   losses = 24   win_rate = 20.0
net_pnl      = -4.37642216   (25.00 -> 20.62357784, -17.5057%)
gross_pnl    = -3.28022857   total_fees = 1.12476319  fee_per_trade = 0.0375
fee_share_of_move = 34.29%   turnover = 76.2551x
total_r      = -9.0      average_r = -0.3   profit_factor = 0.555
expectancy   = -0.14588074   max_drawdown = 6.02285105
validation   = valid: True, 0 errors, 0 warnings
```

Walk-forward OOS (3 chronological folds): **0/3 folds positive**, mean
OOS win rate 20.0%. Baselines on the same window and cost model:
buy_and_hold +0.1570, no_trade 0.0000, simple_trend -0.3210 (28 trades),
random_entry -0.2624 (30 trades). Parameter-sensitivity grid: best cell
ATR×2.5 / TP 1.0R at -0.0537 over 23 trades; **0.0% of grid cells
profitable**, DSR 0.0 vs SR0 0.69094 over 19 trials → *EDGE NOT
ESTABLISHED*. Strategy split: Donchian Breakout 25 trades / -2.6498, ADX
Pullback 4 / -1.4687, Squeeze Breakout 1 / -0.2580.

**This 30-day DOGE window is a losing window, and the export says so in
its own words.** Bootstrap expectancy CI is [-0.3226, +0.0584],
P(expectancy ≤ 0) = 0.9268 — the CI straddles zero, so the run does not
reach significance in either direction. The strategy's expectancy
(-0.1459) is below the window's drift, which the export records as
"Alpha non-positive: expectancy is the window's drift, not skill."
Nothing here is evidence for or against the DOGE leg as a whole; it is
one 30-day sample.

## How the export was verified

The verification is now a repo tool,
[verify_run_export.py](../tools/verify_run_export.py), so the same
checks run on any leg:

```
python -X utf8 -m tools.verify_run_export data/backtests/DOGEUSD_SWING_latest.json \
    --candles 43201 --log backtest_output/doge_swing_1m_30d_stdout.log
```

**55/55 checks passed (exit 0)**; the export alone scores **42/42**.
The failure count is the exit code.

The log cross-check needs the full stdout log, not the launcher's tail
summary: the summary carries the run's own BACKTEST SUMMARY,
walk-forward, ranking and cost sections, but the research section is
printed straight to stdout, so it is only in the export (where the other
checks read `research.baselines`, `bootstrap`, `sensitivity` and
`regime_adjusted`). Both files sit in `backtest_output/`, which is
git-ignored scratch; the durable evidence is the export in
`data/backtests/`.
Every headline number was recomputed from the export's own ledger
rather than asserted:

- identity/coherence: symbol, mode, window length, non-null summary,
  `total_trades == len(trade_summaries)`, wins+losses+breakeven == total
- ledger recomputation: `net_pnl == sum(pnl)`, `gross_pnl`,
  `total_fees`, `expectancy == mean(pnl)`, `total_r`, `average_r`,
  `profit_factor == gross_win/gross_loss`, `win_rate`
- ledger arithmetic: every `balance_after[i] == balance_before[i+1]`,
  first row == `starting_balance`, last row == `ending_balance`,
  `net_pnl == ending - starting`, rows chronological
- derived blocks: `strategy_ranking` re-aggregated per strategy from the
  ledger, `trade_ranking.best[0] == ledger max pnl`
- CI block: `expectancy_ci.trades == total_trades`,
  `expectancy_ci.expectancy == summary.expectancy`, CI brackets the
  point estimate
- registry: experiment entry exists for this `experiment_id`, its
  `result_summary.p_values.net_expectancy_positive` (0.9268) equals the
  export CI's `prob_expectancy_leq_zero`, its summary mirrors the
  export's, its `dataset_manifest.candle_hash` matches the export's
- assumptions: `cost_model` legs and their sources, `exit_policy`,
  instrument spec vs `config.instruments`, `dataset_manifest` symbol /
  resolution / hashes, `code_revision == HEAD`
- research capture: all four baselines present,
  `bootstrap`+`sensitivity`+`regime_adjusted` present, block not hollow
  (13,153 bytes)
- provenance: the dated-archive copy is byte-identical to the export
- **log cross-check**: the nine summary values and the CI/p-value line
  the run printed match the written file exactly (CI compared at the 4
  decimals the log prints)

No hollow-export shape (`HollowExportError`) was raised, and the run's
own validator reported `valid: True` with no warnings.

## The dirty-fingerprint limitation, and where it now stands

Both exports record `dirty: true`, because the working tree is shared
with other agents and is modified. The fingerprint carries a source
hash, not just HEAD, so "run it from a clean revision" is not a
sufficient instruction. What is checkable, and what was checked:

- **DOGE export: `f54c9a43+dirty@4f68a289` == the tree as it stands now.**
  The verifier recomputes `code_fingerprint()` live and compares. So the
  DOGE artefact *can* be reproduced from this checkout as it is, and the
  only way to reproduce it from a clean tree is to check out `f54c9a43`
  and apply the same working-tree deltas.
- **XRP export: `f54c9a43+dirty@c0d50ad3` ≠ live `4f68a289`.** The same
  verifier scores that artefact 54/55, the single failure being "made on
  a tree state that no longer exists" — a decision-relevant package has
  changed since the XRP run. That artefact's numbers remain internally
  coherent and log-consistent; they are simply not re-derivable from
  today's tree. This is the honest limitation the previous session
  stated, now measured by a tool rather than asserted.

Closing that gap means re-deriving the XRP leg on today's tree, so both
artefacts carry `4f68a289`. That re-run was **attempted and did not get
an engine slot**: the machine engine lock was held continuously from
20:41:20 by another agent's engine, and this box runs one engine at a
time by design (two on 4 cores is ~3× slower for both and an OOM risk —
the 2026-10-03 incident). A queued runner polled the lock for ~40
minutes and never saw it free, so it was stopped rather than left to
fire later; the XRP export is untouched (still 16:07:21, 99,786 bytes).
To close the gap, when the machine is free:

```
python -X utf8 -u -m backtesting.backtest_launcher.launch_xrp_swing_1m_30d
python -X utf8 -m tools.verify_run_export data/backtests/XRPUSD_SWING_latest.json --candles 43201
```

Expected: 100% of the 42 export checks pass and the fingerprint check
flips to PASS, giving both legs at one source hash. Re-running also
measures reproducibility across the tree delta: if the XRP trades and
summary come out unchanged, the `c0d50ad3` artefact's numbers did not
depend on that delta.

## Checks run alongside

- `python -X utf8 -m pytest -q tests/test_research_capture.py tests/test_dated_export.py tests/test_cost_model.py tests/test_code_fingerprint.py tests/test_export_candle_window.py tests/test_engine_lock.py tests/test_experiment_registry.py`
  → **123 passed, exit 0** (the guards on the export / research-capture /
  cost-model / engine-lock contract).
- `python -X utf8 -m core.syntax_verify` → **332 sources parse clean,
  exit 0**.
- `python -X utf8 -m core.source_lock status` → no locks held.

## Limits of this record

- **A 30-day window is a sample.** The DOGE number is one losing window;
  it is not a DOGE verdict. The full 97.9-day DOGE leg
  (`launch_doge_swing.py`) was **not** run to completion here.
- **The two legs are not the same calendar period** — same length,
  shifted ~3 days (see above).
- **The run was starved.** The engine logged 31–53% CPU per chunk
  (another engine, the desktop app and the sidebar competing), so its
  27.8 ms/candle and 20-minute wall time are a contended measurement,
  not a speed baseline. The contention is recorded by the engine itself
  in the log.
- **It exercises only the taker/taker cost path.** Maker entries and the
  Scalper Offer were not enabled, so those legs of the cost model remain
  unproven by this run.
- **The XRP leg was not re-derived on today's tree** — another agent's
  engine held the machine lock for the whole window that was available
  (see above). Both artefacts therefore come from *different* source
  hashes, and only the DOGE one is confirmed against the tree as it
  stands.
- **The DOGE export's own log cross-check is the only second record of
  this run.** For the XRP leg the same cross-check passed against its
  16:07 log (54/55, the one failure being the fingerprint), so the
  method is not DOGE-specific.
- A clean-revision reproduction of either artefact was **not** performed
  (it needs a clean checkout at `f54c9a43` plus the same saved candles).
