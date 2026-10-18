# Outstanding-work checklist — verified status, 2026-10-13

The 15-item list this checks was carried as a task list across sessions, not
as a repo file. Each line below is checked against the tree, the tests and
the evidence files **as they stand now**, with the command that decides it.
Statuses are `DONE`, `PARTIAL`, `NOT DONE`, plus `STALE` where the item's
own premise has moved.

Two repairs were made while checking (both verifiable):

- [tools/dead_code_audit.py](../tools/dead_code_audit.py) — the CI safety
  gate was **red**: `decision.decision_engine.funnel_isolation` was newly
  dead and five allowlist entries had rotted (they now have callers). Gate
  now exits 0 and prints
  `clean: no newly dead functions, no stale allowlist entries`.
- [tests/test_dead_code_audit_scope.py](../tests/test_dead_code_audit_scope.py)
  — the reviewed-learning-set pin moved 14 → 13 and unwired 10 → 9, with the
  reason recorded, because `learning.meta_labeling.meta_ship_status` left the
  list the honest way (learning/model_trainer.py consults it now). 9 passed.

---

## The checklist

### 1. Correcting maker fee-floor arithmetic — DONE

Maker-aware floor is in [fee_wall.py](../decision/risk/fee_wall.py) and
[decision_engine.py](../decision/decision_engine.py) (the
`_maker_stop_floor` / `_maker_wall_kwargs` family), guarded by
[tests/test_fee_wall_maker_floor.py](../tests/test_fee_wall_maker_floor.py),
[tests/test_maker_aware_fee_wall.py](../tests/test_maker_aware_fee_wall.py)
and [tests/test_maker_model.py](../tests/test_maker_model.py) — green, exit 0.
Independent confirmation from live data: 5 real maker fills in
`data/execution/realised_fees.jsonl` were charged `0.000236` against the
taker's `0.00059`, i.e. the fee-floor arithmetic's premise holds on the
venue, not just in tests.

### 2. Repairing execution latency telemetry — PARTIAL

`python -X utf8 -m tools.latency_record_audit` still reports
`ack_to_fill_ms` with 69 negative values (worst −1.35e9 ms). Every one of
them is **historian, not current**: grouping the 303 records in
`data/execution/demo_latency.jsonl` by day shows the negatives exist only on
2026-10-02 (47), 10-03 (1) and 10-04 (21); nothing written after 10-04 is
negative, and [execution/latency.py](../execution/latency.py) now refuses an
impossible gap with `fill_time_source="impossible_value"` plus a reason
(pinned by [tests/test_latency_guard.py](../tests/test_latency_guard.py)).
The repair is real. What is **not** repaired:

- `decision_to_fill_ms` is present in **0 of 303** records. The audit's own
  conclusion is that the one number that would answer the question is not
  being captured.
- The newest record (2026-10-13 16:12) has `ack_to_fill_ms`,
  `decision_to_ack_ms`, `decision_to_tick_ms` and `decided_at_epoch_ms`
  all `null`: the demo path now writes nothing rather than nonsense, which
  is the correct failure direction but leaves the segment unmeasured.
- [tools/latency_record_audit.py](../tools/latency_record_audit.py) crashes
  when run as a script path (`ModuleNotFoundError: No module named 'core'`);
  it must be run as `python -m tools.latency_record_audit`. A usability trap,
  not a telemetry bug, but it cost a run to find.

### 3. Reconciling project status documentation — NOT DONE

There is still no single generated source. `docs/REMAINING_WORK_2026_10_03.txt`
Part 8 says RM-1 (feed historical backtests through the validation pipeline)
*"Needs implementation"* while the export pipeline runs that data path today
(`backtesting/validation_pipeline.py`, called by
`tools/feed_backtests_to_validation.py`). README/Phases/current_task/
REAL_MONEY_READINESS remain four independent hand-edited accounts.

### 4. Measuring actual exchange fee tier — PARTIAL (the instrument works; the tier question is answered for the fills we have)

`data/execution/realised_fees.jsonl` holds 814 rows / 814 fills with the
per-fill commission the exchange actually charged. Distribution of
`realised_rate`:

| realised_rate | fills | what it is |
| --- | --- | --- |
| 0.00059 | 505 | the modelled **taker** rate, to the digit |
| 0.000236 | 5 | the **maker** rate — the cheaper leg, measured |
| 0.0 | 130 | zero-commission fills |
| 0.59 / 0.059 / 1.0 | 94 | **mixed scale** (percent vs fraction), all dated 10-03/10-04 |
| null | 75 | underivable, with a reason (`no_commission_field` 55, `no_notional` 20) |

So the account is charged the modelled taker rate on every recent fill: no
discount is visible, which closes R-1's open risk ("if the effective rate is
materially lower, several fee-blocked verdicts change") **for these fills**.
Two residues: the mixed-scale rows are historic but make the field unsafe to
compare across days, and 75 fills are unmeasurable for stated reasons.

### 5. Regenerating entry-context corpus — PARTIAL (regenerated; the gate is red)

`data/research/` now holds eight candidate files — four symbols x two modes,
regenerated 2026-10-11, up to 15 MB each — where the original corpus was one
6,000-candle BTC-only file. But
`python -X utf8 -m tools.corpus_completeness` **exits 1** with 10 problems:

- 8 x `THIN STRATEGY` — e.g. ETHUSD:SWING `ETH Squeeze Breakout` has 7 rows
  against a 30-row need. The cell looks healthy while the strategy is empty.
- 2 x `ORPHAN` — `candidates_XRPUSD_scalp.jsonl`,
  `candidates_XRPUSD_swing.jsonl`. The audit's grid is
  `DEFAULT_SYMBOLS = (BTCUSD, ETHUSD, SOLUSD, DOGEUSD)` and
  [tools/run_corpus_sweep.py](../tools/run_corpus_sweep.py) sweeps the same
  four. **This needs a decision, not a patch**: XRP is now the leading
  real-money candidate (`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md`),
  so either the grid is stale and XRP belongs in it, or the 16 MB of XRP
  evidence is debris from a retargeted sweep. I left it as-is rather than
  decide a scope question unilaterally.

### 6. Revalidating strategies out of sample — PARTIAL

Every `save_run_export` writes walk-forward OOS with per-fold expectancy and
the corpus/leakage discipline lives in the engine
([backtest_runner.py](../backtesting/backtest_runner.py),
[fold_walk_forward.py](../backtesting/fold_walk_forward.py)). What has not
happened: the standing requirement of **three disjoint chronological windows**
per cell, and the DOGE reconciliation (engine vs corpus) that
`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` Gate 3.5 makes
a precondition for admitting DOGE. This session added another data point to
that problem — see "DOGE sign, again" below.

### 7. Establishing reproducible test baseline — BASELINE ESTABLISHED: 4 failed, 0 errors, exit 1

The command (identical to the CI sweep's, minus the six live-only files):

```
python -X utf8 -m pytest tests/ -p no:randomly --tb=short -q -m "not perf" \
  --ignore=tests/test_delta_live.py --ignore=tests/test_exchange_connectivity.py \
  --ignore=tests/test_network_resilience.py --ignore=tests/test_delta_service.py \
  --ignore=tests/test_position.py --ignore=tests/test_wallet.py
```

**232 files, 3082 tests collected, exit 1: 4 failed, 0 errors** (plus ~20
xfail and 2 xpass markers). The complete failure list, with attribution:

| failing test | assertion | whose change |
| --- | --- | --- |
| `test_paper_close_dedup.py::test_dedup_a_close_delivered_three_times_is_counted_once` | `_loss_streak == 0` for one id delivered three times, got 1 | another agent's in-flight `paper_trading/automation.py` (modified, +36 lines), and the test file itself is **untracked** — their new work, their contract to settle |
| `test_reversion_cohort_verdict.py::test_reversion_ports_are_keyed_by_shared_base_name` | `'RSI Reversion'` missing from `BTCUSD` enabled strategies | committed test, modified `config/strategy_config.py` |
| `test_reversion_cohort_verdict.py::test_the_gate_actually_admits_the_ports_on_scalp` | `is_strategy_enabled('BTCUSD','RSI Reversion','SCALP')` is False — *"the round-8 bug all over again"* | same |
| `test_learning_memory.py::test_force_env_bypasses_pause_but_not_static_config` | `'Breakout'` not in `['Order Block','Momentum','Donchian Breakout']` | same |

None of the four is in a file this session touched, and none is
`test_dead_code_audit_scope.py` or `test_demo_autopilot.py` (both green
here). Three of the four involve files other agents have modified relative
to HEAD, so they are most likely in-flight work rather than committed red —
this was **not** confirmed by reverting anyone's changes, which is not a
thing to do in a shared tree.

The one failure that *was* ours: the family `test_demo_autopilot.py::TestRoster::test_require_positive_excludes_unmeasured_cells`
asserted `DOGEUSD SWING` is admitted, and our DOGE 30d proof run had
overwritten the cell's 140,976-candle export with a 43,201-candle window
reading −0.1459 (see item 6 and the DOGE proof doc). `symbol_allowed()`
re-reads that file by design. Restoring the cell's own window took it back
to 82 trades / +0.0721 and that file's 31 tests back to green.

The lesson is the one the test's own comment predicts: an assertion pinned to
a data file the next round overwrites tests the data, not the code.

**This baseline is reproducible from the tree as it stands**: same command,
same 4 failures, since none of them depends on wall-clock or reruns.

### 8. Adding static quality and UI contract gates — PARTIAL (fixed one red gate)

[.github/workflows/tests.yml](../.github/workflows/tests.yml) already carries
five jobs: the pytest sweep, `core.syntax_verify`, journal-quarantine
hygiene, the safety gate (`risk_gate_audit` + safety contract tests +
`dead_code_audit` + the kill-switch grep), and a separate non-blocking perf
job. Absent: any static analysis — no ruff, mypy/pyright, coverage threshold,
secret scan or dependency audit — and `requirements.txt` is unpinned.
`tools/dead_code_audit.py` inside the safety gate **exited 1**; repaired
above, now exit 0.

### 9. Verifying desktop app stability — NOT VERIFIED (register is 10 days old, and live evidence contradicts it)

[docs/FRONTEND_HEALTH_ISSUES.md](FRONTEND_HEALTH_ISSUES.md) is a good
register, last audited 2026-10-03: #1 and #2 fixed; **#3** (terminal refresh
2.87 s against a 3 s timer) #4, #5, #6, #7, #11 open. Current evidence says
#6 is *not* fixed: `backtest_output/watchdog.log` shows
`relaunched (heartbeat stale)` at 10-12 09:58, 20:16, 20:20, 22:15 — five
relaunches in one day, the exact symptom #6 describes. New this session:
the same log fires `round catch-up fired (no completion marker for
2026-10-13, no running round)` every ~5 minutes from 20:19 to 20:40, which
reads as a retry loop that never marks its attempt. Neither was
investigated further here (the app is running, and stopping it needs the
operator).

### 10. Hardening persisted trade state — DONE

The writer is lifecycle-correct
([trade_database.py](../storage/database/trade_database.py) `save_open` /
`update_trade`, ids stamped, reason persisted), with reconciliation
([tools/reconcile_trades_db.py](../tools/reconcile_trades_db.py),
[paper_trading/quarantine_reconcile.py](../paper_trading/quarantine_reconcile.py))
and the guards [tests/test_paper_quarantine_reconcile.py](../tests/test_paper_quarantine_reconcile.py)
and [tests/test_execution_journal_quarantine.py](../tests/test_execution_journal_quarantine.py)
— all green in this session's guard run.

### 11. Enforcing portfolio-wide risk limits — DONE

`python -X utf8 tools/risk_gate_audit.py` → **exit 0**: every aggregate cap
reachable, every path that reaches the venue passes a gate or the safety
service, and nothing auto-clears the kill switch. The tool prints its own
honest limit: it proves the caps *fire*, not that the limits are set right —
`$250` being the right number is a policy decision, not a code fact.

### 12. Completing research validity gates — PARTIAL/NEAR

Automatic on every export: dataset manifest + candle hash, code fingerprint
(HEAD + source hash + dirty flag), experiment registry entry, bootstrap
expectancy CI, `p_values.net_expectancy_positive` for the BH family,
deflated Sharpe and a parameter-sensitivity grid. Outstanding: the standing
**80% OOS win-rate approval rule is still the approval rule** (P0-2 asks for
a risk-adjusted policy: minimum n, Wilson/Bayesian bounds, net-of-cost
expectancy, PF, drawdown), and the disjoint-window requirement in item 6.

### 13. Collecting maker-fill evidence — NOT DONE (evidence still uncollected)

The plumbing works and now has traffic:
`data/execution/maker_events.jsonl` holds 4 x `REST_PLACED`, 1 x
`REST_CANCELLED_TIMEOUT`, 1 x `REST_CANCELLED_DISARMED`, 1 x
`MISSED_OPPORTUNITY`. `python -X utf8 tools/maker_fill_report.py`:

```
rests placed 2    resolved 1 (1 open)    FILLED 0   0.0%
   not filled: REST_CANCELLED_DISARMED 1
   fee saving actually banked: 0.0000
```

So zero fills remain, and the one resolved rest was cancelled by a disarm
rather than lost to the market. Also visible: 389 `RECONCILE` rows of which
**9 are `unresolved`** — venue/journal divergence that could not be settled.

### 14. Auditing OOS and leakage evidence — DONE (checklist agrees)

Corpus walk-forward still reads NEGATIVE, embargo/purge folds are in the
engine, and the pm3/pm4 acceptance tools exist
([tools/pm3_recheck.py](../tools/pm3_recheck.py),
[tools/pm4_acceptance.py](../tools/pm4_acceptance.py)). Nothing found this
session that contradicts the "done" mark.

### 15. Adding UI contract coverage — PARTIAL

[tests/test_decision_contract.py](../tests/test_decision_contract.py) (13
tests) is the contract suite and does exercise `TerminalStateService`
mapping. There is no dedicated contract suite for the terminal panels
themselves (positions, funnel, maker, latency, strategy-efficiency widgets),
which is what the "UI contract" item asks for.

---

## DOGE sign, again (a new measurement, not a verdict)

This session's DOGE SWING 30-day window (2026-09-10 → 10-10, 43,201 candles,
30 trades) reads **expectancy −0.1459, 0/3 OOS folds positive**, while the
same cell on its 140,976-candle window reads **+0.0721 over 82 trades**. Same
symbol, same mode, same cost model, different window length and sample size,
opposite signs. That is the instability
`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` Gate 3.5 makes a
blocker for DOGE, measured a third time rather than argued.

## XRP SWING 30d re-derived: the strategy reproduces, the money does not

The XRP SWING 30d leg was re-run on the current tree (HEAD `bbab5826`,
working tree dirty) once the engine lock was free, then diffed field by
field against the export it replaced (`f54c9a43`, kept aside at
`%TEMP%/xrp30d_rerun/xrp_swing_before.json`).

| | before (`f54c9a43`) | after (`bbab5826`) |
| --- | --- | --- |
| trades | 42 | 41 |
| win rate | 42.86% | 43.90% |
| net PnL | 31.7566 | 34.9117 |
| expectancy | 0.756110 | 0.851504 |
| profit factor | 1.3967 | 1.4386 |
| P(expectancy <= 0) | 0.1563 | 0.1287 |
| total fees | 15.8241 | 15.9308 |
| candle_count / resolution | 43,201 / 1m | 43,201 / 1m |
| candle_hash | `de589e77...` | `f215c0f7...` |
| source_hash | `318:c0d50ad3...` | `319:4f68a289...` |

Of the **39 trades both runs take, every decision field is identical** --
entry, stop loss, take profit, exit, exit reason, outcome, regime,
confidence, entry factors, leverage, lot size, signal id, duration -- and
**every money field differs**: lots 70 -> 72, `balance_before` 107.29 ->
109.74, and entry fee, exit fee, gross PnL, net PnL, risk amount and
`trade_number` with them. Three trades exist only in the first run, two
only in the second.

Read together, this is not "the numbers reproduce" and it is not "the
code changed". The signal and geometry layer reproduced exactly; the
money layer did not, and the variable is not the source hash:

- the window is the same **length** (43,201 1m candles) with a different
  **hash**, so the candle file's contents moved between the runs;
- position size compounds off running equity, so a different equity path
  re-sizes every trade (70 -> 72 lots on the first shared trade) and every
  dollar figure follows it;
- the headline expectancy moved **+0.095 (+12.6%)** with no change to the
  decision path, and both runs' 95% CIs still straddle zero.

**The rule this implies (Gate 3.1):** a cell's numbers are comparable
across runs only when `dataset_manifest.candle_hash` matches. Pinning the
source hash is not enough -- the candle archive has to be pinned with it,
which is the same stale-archive problem Gate 0.7 part 2 is about.

## `verify_run_export` is now a required gate in the round runner

A leg's export failing self-consistency can no longer be recorded as a
round result:

- [backtest_output/run_round.sh](../backtest_output/run_round.sh) verifies
  each leg's export with `tools.verify_run_export` immediately after the
  launcher exits, and on failure sets a round-level flag, writes the
  failed check names into the round log, and **refuses the completion
  marker** (`data/backtests/output/.round_done_<date>`) with a non-zero
  exit. That marker is exactly what `catchup_round.ps1` tests before
  re-firing a round, so the day is left without a recorded result instead
  of with a plausible wrong one.
- [tools/verify_run_export.py](../tools/verify_run_export.py) now counts
  **self-consistency** failures (summary vs its own ledger, balance
  chain, ranking blocks, CI block, registry, archived bytes) separately
  from **provenance** failures (`code_revision == HEAD`,
  `code_fingerprint == the tree as it stands now`). Drift is still
  measured and printed on both paths; it just is not allowed to be the
  reason a legitimate leg is refused. Without the split, **5 of the 6
  saved exports fail today** -- all five on drift alone, with zero
  self-contradictions -- and a gate that fires on every leg of every
  round is a gate that gets muted.
- The offer-round runner
  ([tools/run_xrp_doge_offer_round.py](../tools/run_xrp_doge_offer_round.py))
  gates on the self-consistency half and now prints each leg's revision
  verdict plus a round-level `REVISION DRIFT` line.

Verified two ways, not by reading the code: the shipped gate block was
lifted out of `run_round.sh` and run in both directions -- a
self-consistent export passes and leaves the flag at 0; an export whose
summary claims 46 trades over a 41-trade ledger fails, sets the flag to
1, and lands `FAIL summary.total_trades == len(trade_summaries) | 46 vs
41` in the round log. [tests/test_round_export_gate.py](../tests/test_round_export_gate.py)
went from 5 tests to 9, pinning the drift/contradiction split and the
gate-before-marker ordering.

**Known remaining hole, left deliberately:** a launcher that exits
non-zero still does not withhold the marker, so a leg that *crashed*
(rather than lied) is still recorded. That was out of scope here: making
a crash refuse the round turns one failed night into a catch-up retry
loop every ~5 minutes, which is an operational decision, not a gate.

## What this session could not verify

- Whether the 3 failures in other agents' in-flight files are *their*
  experiments or regressions — attributing that needs the files, which they
  hold. The suite result itself is measured (item 7).
- Item **9**'s current state needs the app stopped or the operator's eyes.
- Item **4**'s "real tier" beyond the fills in the journal: the account page's
  rupee discount figures still cannot be converted to a rate without the
  traded notional.
- Item **5**'s orphan decision, and item **12**'s 80%-rule replacement —
  both are policy choices, not code.

## Next actions, in order

0. **Get the suite green again** — 4 failures, three of them in files other
   agents hold (`paper_trading/automation.py`, `config/strategy_config.py`).
   The close-dedup one is the Gate 1 P0 invariant from
   `docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` ("repeated
   close notifications count as one loss"), so it is a money-safety item,
   not a test chore.
1. Decide the corpus grid: add XRPUSD (and PAXGUSD?) to
   `tools/corpus_completeness.py` + `tools/run_corpus_sweep.py`, or delete the
   XRP evidence deliberately. Either way the gate stops exiting 1 on it.
2. Wire the fill timestamp through so `decision_to_fill_ms` stops being null
   in every record (item 2) — the segment is the number the whole exercise
   exists to produce.
3. Close the thin-strategy corpus gaps (8 cells below 30 rows) by sweeping the
   missing strategy x symbol cells, or record them as deliberately out of
   scope.
4. Re-check frontend #6 against the watchdog log after the next app restart,
   and investigate the 5-minute `round catch-up` loop.
5. Add the static gates that are still missing: ruff + a secret scan +
   pinned requirements (the CI already runs everything else).
6. Replace the 80% win-rate approval rule with the risk-adjusted policy
   (P0-2), so the validity gates and the approval bar stop disagreeing.
7. Pin the candle archive alongside the source hash before comparing any
   cell across runs: the XRP 30d re-run above moved every money figure
   (+12.6% expectancy) with the data file, not with the code. Two open
   sub-questions: which archive each leg should read, and whether a
   launcher that CRASHES (rather than lies) should also withhold the
   round's completion marker instead of only logging its exit code.
