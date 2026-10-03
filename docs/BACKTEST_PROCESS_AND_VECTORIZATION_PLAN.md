# Backtest Process, Results Layout, and Speed Plan

**Purpose:** one place that answers four operator questions end to end — how to
check a round, where results land, why results are bad, and how the engine gets
faster.

**Last verified against the exports:** 2026-10-03, all four legs
(`data/backtests/{SYMBOL}_{MODE}_latest.json`).

**Related documents** — this file consolidates and links; it does not replace:

| Document | Covers |
| --- | --- |
| `docs/SCHEDULED_TASKS.md` | scheduled-task protocol and laptop rules |
| `docs/BACKTEST_SPEED_RESEARCH.md` | measured speed diagnosis and prior fixes |
| `docs/ROUND_LOSS_ANALYSIS.md` | earlier round loss evidence (Sept 20) |
| `docs/ML_PIPELINE.md` | training-row, features, model design |
| `docs/SCALP_FEE_REDESIGN.md` | scalp geometry and fee redesign |
| `docs/MAKER_FEES_AND_EXIT_MODEL_2026_10_02.md` | maker-fill and exit-model work |
| `docs/VALID_GATE_DIAGNOSIS_2026_10_02.md` | validation-gate diagnosis |

---

## 1. Checking round status

### 1.1 The status window

Double-click **`backtest_status.bat`** in the project root. It runs
`python -m tools.backtest_status`, which reads the live heartbeat files and
prints a per-leg table: state, symbol, mode, percent, ETA, candles analysed,
trades, balance, age, error.

Heartbeats are written by the running launcher to
`data/backtests/progress/<pid>.json` — one file per running process. Fields:

```
status, symbol, mode, pid, analyzed, total, percent,
trades, balance, eta_seconds, elapsed_seconds, updated_at, seq
```

`seq` increments on every write. `updated_at` is how the status tool detects a
stalled leg: an old timestamp is reported stale rather than silently shown as
running.

### 1.2 The round-level checker

`tools/check_round.bat` is the coarser view: scheduled-task status, the python
process list (a backtest engine is roughly 2–3.5 GB), the tail of
`backtest_output/round_log.txt`, and the latest per-run summaries via
`python -m tools.round_summary`.

### 1.3 How a round actually runs

```
AEGIS_BacktestRound (Windows Task Scheduler)
  -> backtest_output/run_round.bat
     -> backtest_output/run_round.sh
        -> leg 1  launch_btc_swing  -> backtest_output/btc/newswing1.txt
        -> leg 2  launch_eth_swing  -> backtest_output/eth/newswing1.txt
        -> leg 3  launch_btc_scalp  -> backtest_output/btc/newscalp1.txt
        -> leg 4  launch_eth_scalp  -> backtest_output/eth/newscalp1.txt
```

Legs run **sequentially, one at a time**. Each transition is timestamped into
`backtest_output/round_log.txt` (`=== BTC swing start ===`, the leg's exit code,
`=== round complete ===`), so that log is the ground truth for which leg died.

### 1.4 The two locks — do not bypass these

`backtest_output/run_round.sh` takes **two** locks before starting:

1. `backtest_output/round.lock` — a bash pid lock guarding this script (created at round start and deleted on exit, so it is normally absent between rounds).
2. `tools.engine_lock_cli acquire` — the shared engine lock.

Lock 2 exists because of a real incident on 2026-10-03: `tools/run_round_legs.py`
never consulted the bash lock, so a second full engine started while a round was
already running. Two engines on 4 cores with 1.16 GB free RAM drove the locked
ETH swing leg to 4.4% of one core and **11 h 49 m** to get through a third of its
own logged candle rate. One implementation, two callers — do not add a third
lock variant.

A stale lock (pid no longer alive) in `backtest_output/round.lock` is replaced automatically, so a crashed round
never blocks the next night. A live lock causes a clean skip with exit 0.

**Rule: never launch a launcher by hand in parallel with a round.** If a leg
fails, fix the cause and re-run the whole round through the scheduler.

### 1.5 Completion marker and dated folders

A round counts as **DONE for today only if it reached `=== round complete ===`**,
which writes `data/backtests/output/.round_done_<YYYY-MM-DD>`. A round that died
mid-run writes no marker, so the catch-up re-runs it from scratch in the next
serial folder.

`backtesting.dated_export begin` opens a per-round folder **before** the first leg
and `end` closes it after the loop, producing one dated folder in both
`data/backtests/output/` and `data/backtests/progress/`. This is how a round is
distinguished from a one-off manual run.

---

## 2. Where results are saved

### 2.1 One result pair per launcher — nothing is shared

| Launcher | Human-readable log | Machine-readable export |
| --- | --- | --- |
| `launch_btc_swing` | `backtest_output/btc/newswing1.txt` | `data/backtests/BTCUSD_SWING_latest.json` |
| `launch_eth_swing` | `backtest_output/eth/newswing1.txt` | `data/backtests/ETHUSD_SWING_latest.json` |
| `launch_btc_scalp` | `backtest_output/btc/newscalp1.txt` | `data/backtests/BTCUSD_SCALP_latest.json` |
| `launch_eth_scalp` | `backtest_output/eth/newscalp1.txt` | `data/backtests/ETHUSD_SCALP_latest.json` |

**Answering the question directly: no, the four launchers do not write one shared
result file.** Each leg overwrites its own two files. No launcher produces a
fifth combined artifact. A combined view is produced on demand by
`python -m tools.round_summary` (and by the `AEGIS_RoundSummary` task into
`backtest_output/round_summary.txt`) — but that is a *read* of the four exports,
not something the legs produce.

Two cautions:

- **Each run overwrites all four `data/backtests/{SYMBOL}_{MODE}_latest.json`
  exports.** A round's four legs overwrite the previous round's four exports.
  Use the dated folders from §1.5 when comparing rounds.
- **Other symbols may also have exports.** `data/backtests/` can hold
  `SOLUSD_*` and `DOGEUSD_*`. Those are dormant per the 2026-09-27 operator
  decision (BTC+ETH must be proven first); SOL/DOGE collect data in the live app
  only. Do not read a SOL/DOGE export as a round leg.

### 2.2 What the text log contains

In order, as produced by the shared report formatter:

1. **Header** — symbol, mode, loaded candle count.
2. **Timing** — `[timing] candle N/total: chunk X ms/candle, cumulative Ys,
   trades Z` every 10k candles. Read this first when a leg is slow: a `chunk`
   figure that jumps means contention (another engine running) or pathological
   candle density, not normal work.
3. **Summary** — trades, wins, losses, win rate, long PnL, short PnL, total PnL,
   total R, average R, profit factor, expectancy, max drawdown.
4. **Cost headline** — `gross | fees | net`, turnover, fee per trade, fee/move
   %, plus an explicit `FLAG: churn or fee-wall` when turnover > 20x or
   fee/move > 50%.
5. **Break-even line** — break-even win rate at the realized payoff ratio `b`,
   and whether actual win rate is above or below it.
6. **Strategy ranking** — sorted by PnL, with trades, WR, PnL, avg R, PF.
7. **Strategy details** — long/short split per strategy, labelled
   `INSUFFICIENT SAMPLE` / `LOSING SAMPLE` / `PROFITABLE SAMPLE`. The validator's
   minimum is 30 completed trades per strategy.
8. **Trade ledger** — per trade: number, strategy, side, regime, entry, exit,
   PnL, R, exit reason, duration, RSI, ATR, EMA20/50, confidence, risk.
   **Capped at 40 rows in the text**; earlier trades are omitted with an
   explicit note and the full data lives in the JSON export.
9. **Walk-forward (OOS)** — 3 chronological folds, strictly after IS, per-fold
   win rate / expectancy / PF, broken out by strategy|regime, plus an
   OOS-consistency count.
10. **Baselines** — buy-and-hold, no-trade, simple-trend, random-entry over the
    last 1500 candles with the same cost model. Note the printed caveat that
    strategy trades are **not** rebased to that window.
11. **Parameter sensitivity map** — the ATR-stop x TP(R) grid, PnL net of fees,
    best cell marked, PSR/DSR, and `stability_share`.
12. **Bootstrap expectancy CI** — 95% interval, `P(expectancy <= 0)`, the
    regime-adjusted alpha-per-trade, and the explicit drift-vs-skill verdict.
13. **Backtest vs paper evidence** — per strategy|regime row against the paper
    record, with `INSUFFICIENT DATA` wherever the paper side has no trades yet.
14. **Saved paths** — confirmation lines for the comparison file and the export.

### 2.3 What the JSON export contains


Everything above, plus what the text log drops:

- `trade_summaries` — **the full array of every trade**, not capped at 40, each
  with `balance_before`/`balance_after`, `quantity`, `lots`, `lot_size`,
  `entry_fee`/`exit_fee`/`total_fees`, `gross_pnl` vs `pnl` (net), `risk_amount`,
  `risk_per_unit`, `r_multiple`, `opened_at`/`closed_at`, `duration_*`,
  `entry_factors` (the entry indicator snapshot: `atr14`, `ema20`, `ema50`,
  `macd`, `rsi14`, `risk_score`, `stop_loss`, `take_profit`, and the
  confirmation flags), and `signal_id`.
- `strategy_stats` — per strategy: trades, wins, losses, long/short counts and
  PnL, win rates, `fees`, `gross_pnl`, `pnl`, `average_r`, `profit_factor`.
- `trade_ranking` — best 10 and worst 10 by PnL, plus a `by_exit_reason`
  breakdown (e.g. STOP LOSS count and total PnL vs TAKE PROFIT).
- `dataset_manifest` — **provenance, and the reason a run is reproducible**:
  `candle_count`, `candle_hash`, `manifest_hash`, `code_revision`, `exchange`,
  `resolution`, `timezone`, `symbol`. Compare `code_revision` across runs before
  attributing a PnL difference to strategies — if the revision changed, so did
  the strategy code.
- `cost_model` — the provenance of every fee assumption: `entry_leg`,
  `entry_maker_rate`, `entry_taker_rate`, `exit_leg`, `exit_rate`,
  `expected_entry_rate`, `maker_fill_probability`, and the two `*_source` fields.
- `exit_policy` — `exit_model`, `breakeven_at_r`, `trail_atr_mult`,
  `partial_fractions`, `exit_model_env` (which env var can override it).
- `research` — full `baselines` blocks including per-trade detail, `bootstrap`,
  `regime_adjusted`, and the complete `sensitivity` cells array.
- `expectancy_ci`, `instrument` (lot size, tick size), `experiment_id`.

### 2.4 Secondary artifacts written by a round

| Path | Written by |
| --- | --- |
| `data/learning/backtest_paper_comparison.json` | `backtesting/evidence_comparison.py`, run by every launcher |
| `backtest_output/round_log.txt` | `backtest_output/run_round.sh` |
| `backtest_output/round_summary.txt` | `tools.round_summary` via the `AEGIS_RoundSummary` task |
| `data/backtests/output/.round_done_<date>` | end of `backtest_output/run_round.sh` |
| `data/backtests/progress/<pid>.json` | the running launcher |

---

## 3. Why the results are poor

### 3.1 The four legs as they actually stand

Read directly from the four `data/backtests/{SYMBOL}_{MODE}_latest.json`
exports. This matters: **a text log
can be truncated mid-leg while the JSON is complete.** ETH swing's text log
stops at 50k candles, but its export is a finished 136,278-candle run.

| Metric | BTC swing | BTC scalp | ETH swing | ETH scalp |
| --- | --- | --- | --- | --- |
| Candles | 136,546 | 136,307 | 136,278 | 136,331 |
| Trades | 42 | 172 | 18 | 57 |
| Win rate | 38.10% | 30.23% | 44.44% | 31.58% |
| Gross PnL | +7.71 | +18.58 | +6.73 | +7.88 |
| Fees | −5.09 | −28.21 | −2.67 | −8.99 |
| **Net PnL** | **+2.62** | **−9.63** | **+4.06** | **−1.11** |
| Profit factor | 1.108 | 0.911 | 1.356 | 0.976 |
| Expectancy | +0.062 | −0.056 | +0.225 | −0.019 |
| Max drawdown | 8.35 | 17.73 | 5.64 | 16.86 |
| Turnover | 172.5x | 956.4x | 90.6x | 304.9x |
| Fee / move | 65.99% | 151.82% | 39.72% | 114.08% |

**Correction to an earlier reading:** ETH swing is not a zero-trade failure. It
completed with the best numbers of the four — 44.44% WR, PF 1.356, and the only
leg comfortably under the churn flag on fee/move.

### 3.2 Contributor 1 — the fee wall (dominant on both scalp legs)

The cost model in every export is taker on both legs:

```
entry_leg: taker      entry_taker_rate: 0.00059
exit_leg:  taker      exit_rate:        0.00059
maker_fill_probability: 0.0
```

That is 11.8 bps round trip before slippage. The consequence is arithmetic, not
discretionary:

- **BTC scalp:** 172 trades produced 28.21 of fees against 18.58 of gross
  movement — fees were **1.52x the gross move**. The strategy was directionally
  fine and still lost money.
- **ETH scalp:** 8.99 of fees against 7.88 of gross — **1.14x**.
- **BTC swing:** 5.09 against 7.71 — 0.66x. Still flagged, because 172x
  turnover is not what swing geometry should cost.
- **ETH swing:** 2.67 against 6.73 — 0.40x. The only leg well clear of the wall.

The two legs that clear the churn flag are exactly the two low-turnover legs.
**Turnover is the variable that matters**, and scalp geometry as configured
generates it.

### 3.3 Contributor 2 — the short side is broken on every leg

| Leg | Short trades | Short WR | Short PnL |
| --- | --- | --- | --- |
| BTC swing | 12 | 16.67% | −6.35 |
| BTC scalp | 60 | 21.67% | **−15.42** |
| ETH swing | 3 | 0.00% | −3.35 |
| ETH scalp | 15 | 0.00% | **−17.24** |

Longs, same runs: BTC swing 46.67% / +8.98, BTC scalp 34.82% / +5.79, ETH swing
53.33% / +7.40, ETH scalp 42.86% / +16.13. **Longs are profitable or flat on all
four legs; shorts lose on all four.**

Total short bleed: **−42.36**. Total long gain: **+38.30**. The longs roughly
fund the shorts and nothing is left over.

Two short samples went **0-for-3** and **0-for-15** (ETH swing, ETH scalp).
A 0-for-15 sample is strong evidence of a defect, not bad luck — at the observed
payoff ratio that is a low-single-digit p-value against random.

This is a **defect to investigate, not a parameter to tune.** It is the highest-
value finding in this document.

### 3.4 Contributor 3 — one strategy dominates volume and loses

**BTC scalp:** `BTC MACD Momentum` is 135 of 172 trades (78% of all activity),
28.15% WR, **−16.33 PnL, PF 0.816**. `BTC Donchian Breakout` on the same leg is
32 trades, 37.50% WR, **+5.69, PF 1.337**.

Two strategies, same symbol, same candles, same cost model — one bleeds, one
makes money. The loss is concentrated in the higher-frequency strategy.

**ETH scalp:** same shape, different name. `ETH ADX Pullback` is 46 of 57 trades
at 30.43% WR, −3.23, PF 0.915, against `ETH Squeeze Breakout` at 8 trades /
37.50% / +1.85.

Pattern across both scalp legs: **the high-frequency strategy takes most of the
volume and all of the loss.** The low-frequency strategies are small-sample but
positive in every case.

### 3.5 Contributor 4 — no parameter stability at all

Every leg reports `stability_share = 0.0%` — **not one of the 25 cells in the
ATR-stop x TP(R) grid is profitable.** The grid is net of fees. Even the best
cells are negative: −0.74 (BTC swing), −1.24 (BTC scalp), −0.24 (ETH scalp).

Combined with the bootstrap CI straddling zero on all four legs, this means the
results are not "a good configuration dragged down by fees" — there is no
configuration in the searched space with a demonstrated edge on this sample. The
`edge not established` verdicts are correct and must not be overridden.

### 3.6 Contributor 5 — walk-forward does not confirm

| Leg | OOS folds positive | Mean OOS WR |
| --- | --- | --- |
| BTC swing | 2 / 3 | 38.09% |
| BTC scalp | 1 / 3 | 30.25% |
| ETH swing | — (18 trades, below minimum sample) | — |
| ETH scalp | 1 / 3 | 31.58% |

Both scalp legs fail OOS on two of three folds. In-sample-to-out-of-sample decay
is the normal signature of an overfit parameter set, and it is consistent with
the 0% stability result in §3.5 rather than independent of it.

### 3.7 Contributor 6 — alpha is drift, not skill

The regime-adjusted block subtracts the window's own drift from expectancy. On
both scalp legs the residual is negative: BTC scalp `alpha_per_trade −0.0708`,
ETH scalp `−0.0279`. On BTC swing it is barely positive (`+0.0019`) with a CI
of `[−0.32, +0.46]` — indistinguishable from zero.

So even where gross PnL is positive, the strategy is not extracting return
beyond what buy-and-hold captured over the same window.

### 3.8 Do not confuse this with the roster bug

`docs/BACKTEST_SPEED_RESEARCH.md` §1 records a separate, already-fixed defect
where the backtest ran the shared 12-class roster instead of the per-symbol
moulds, producing an apparent BTC regression (18 trades, WR 22.2%, PF 0.35).
That was wrong strategy code and was exonerated — fees were not the cause in
that round. The four exports analysed above were produced after the roster fix.
Do not attribute current results to that bug.

### 3.9 Ranked action list

| # | Action | Expected effect | Evidence |
| --- | --- | --- | --- |
| 1 | Investigate the short side as a **defect** | up to +42.36 of headroom across four legs | §3.3 |
| 2 | Cut scalp turnover, or raise scalp TP so fee/move falls under 100% | BTC scalp needs ~9.6 of fee relief to break even | §3.2 |
| 3 | Gate or down-weight the high-frequency strategy on scalp legs | isolates −16.33 and −3.23 of concentrated loss | §3.4 |
| 4 | Keep swing geometry — the only place edge is visible | ETH swing already clears churn | §3.2 |
| 5 | Do **not** tune to fix the sensitivity grid | 0% stability means there is nothing to tune toward | §3.5 |

---

## 4. Speed plan

### 4.1 Correction: no Polars, no vectorbt, no numba JIT

An earlier draft of this document proposed replacing the indicator layer with
Polars + vectorbt + numba. **That plan is wrong for this codebase and is
withdrawn.** Two decisions already on record contradict it:

1. **JIT is banned.** `docs/BACKTEST_SPEED_RESEARCH.md` §2.4: numba's typing
   machinery "retained ~1.2 GB on the 2026-09-24 run". That OOM risk on a
   4-core / low-RAM laptop is disqualifying on its own.
2. **Full vectorization silently changes results.** The same doc §4: a fully
   vectorized engine gets fee-per-fill, partial exits, and trailing stops wrong.
   AEGIS's geometry seam (strategy-owned SL/TP), the partial-profit Donchian
   tune, and the cost model are exactly the logic vectorizers break.

The adopted pattern is the **hybrid**: keep the event loop for position, fee,
and partial-exit realism; push stateless work into precomputed series.

### 4.2 Already built — do not rebuild

| Component | What it does |
| --- | --- |
| `indicators/numpy_engine.py` (468 lines) | numpy kernels for the hot loop; equivalence to the pandas path pinned at 1e-9 by `tests/test_indicator_numpy_equiv.py` |
| `indicators/series_engine.py` (253 lines) | one whole-archive pass builds every indicator as an array; O(1) per-candle reads instead of O(window) |
| Wilder smoothing via `scipy.signal.lfilter` | the `ewm(alpha=1/p, adjust=False)` recursion *is* an IIR filter; bit-identical, C loop |
| Zero-copy window arrays | numpy slices attached to `analysis["window_arrays"]`, no re-extraction from dicts |
| mtime-keyed caches | paper positions and learning artifacts re-read only on actual change |
| Swing reuse | `SwingDetector.detect` runs once per candle, result handed to both consumers |
| Session from the candle | `SessionEngine.calculate(ts)` derives the session from the candle's own timestamp |
| `backtesting/fast_sweep.py` | fast sensitivity sweep (the export reports it as `engine: fast_sweep`) |
| `tools/parity_check.py`, `tools/ab_compare.py`, `tools/ab_ewm.py`, `tools/bench_backtest_slice.py`, `tools/profile_backtest_slice.py`, `tools/bench_window_kernels.py` | the exactness and benchmark harness |

**Measured effect:** round 7 was 1 h 45 m for 133,689 candles (~22 candles/sec).
Round 8 with these fixes landed at **26–32 min per leg**. That work is done.

### 4.3 Remaining levers, in ranked order

From `docs/BACKTEST_SPEED_RESEARCH.md` §5.

**Lever 1 — HTF incremental state (highest value).**
The 5m/15m higher-timeframe aggregates only change in the *edge bucket* when a
1m candle lands. The engine currently recomputes HTF EMA/RSI over the aggregate
window every 1m candle. Maintaining running HTF state instead turns the last
O(n)-per-candle cost into O(1). Largest remaining item.

- Owner files: `market/` HTF aggregate code.
- Proof: `python -m tools.bench_backtest_slice` before/after, and
  `tools/profile_backtest_slice.py` showing the HTF block fall out of the top
  self-time entries.

**Lever 2 — decision-chain short-circuit ordering.**
Most candles die at cheap gates. Reorder so the cheapest rejections run first —
regime and confidence floors before the structure engines.

- Owner files: the decision chain.
- Proof: re-profile after Lever 1. The metric is how many `total_decisions`
  reach deep evaluation, not wall clock alone.

**Lever 3 — parallel legs.**
The four legs are independent processes. Running the BTC pair and the ETH pair
concurrently halves wall clock **if** there are free cores and RAM. The existing
guardrail still holds: never two *rounds*; legs within one round are the safe
case. `tools/parallel_round.py` and `tools/run_round_legs.py` already exist. Any
change here must take the same `tools.engine_lock_cli` lock, and the RAM budget
must be checked first — one engine is 2–3.5 GB and the 2026-10-03 incident was
precisely an out-of-memory contention failure.

**Lever 4 — GPU / CuPy.** Parked. Not worth it at this data volume, and the
laptop has no spare memory headroom.

### 4.4 The exactness contract — non-negotiable

Every lever above is a pure speed change. If a leg's trades, prices, or PnL
change, the lever is **wrong**, regardless of how much faster it is.

Required green before any lever merges:

- `python -m pytest tests/test_indicator_numpy_equiv.py` — indicator identity.
- `python -m tools.parity_check` — engine parity against the reference.
- `python -m tools.ab_compare` — A/B signature comparison.
- Two runs over identical candles must produce **byte-identical decision
  signatures.** This determinism property was established by the
  session-from-candle fix and must not regress.

Useful side effect: `dataset_manifest.code_revision` records which code produced
a result. Confirm you are comparing the same engine before attributing a PnL
change to a strategy change.

---

## 5. Splitting the speed work across two agents

**Yes, it parallelizes — with disjoint file ownership.** The failure mode is two
agents both editing `backtesting/backtest_engine.py`.

### 5.1 Ownership boundary

| | Agent A — Performance | Agent B — ML feature pipeline |
| --- | --- | --- |
| **Goal** | Levers 1 and 2 (HTF state, gate ordering) | Feature store, labels, time splits |
| **Owns (edits)** | `market/` HTF aggregate code; the decision-chain gate order | `learning/` feature extraction; label generation; forward-return horizons; train/val/test splits; feature-store writer |
| **Reads, never edits** | `indicators/series_engine.py`; anything in `learning/` | `market/`, `indicators/*`, `backtesting/backtest_engine.py` |
| **Must keep green** | `tests/test_indicator_numpy_equiv.py`, `tools/parity_check.py` | `tests/test_indicator_numpy_equiv.py`, `tools/parity_check.py` |
| **First milestone** | Lever 1 lands with parity green | Feature store builds from existing series arrays |

### 5.2 Single-owner files

**Single-owner, never co-edited:**

- `backtesting/backtest_engine.py`
- `indicators/*`
- the shared `StrategyEngine` in `strategy/`
- `tools/engine_lock_cli.py` and `backtest_output/run_round.sh` (the lock
  contract — see §1.4)

If Agent A needs a change in one of these, it proposes it and stops; it does not
edit concurrently.

### 5.3 Sequencing constraint — important

Agent B's *first* milestone has no dependency on Agent A, so both can start
immediately.

But **Agent B's training milestone must wait until Lever 1 lands.** Lever 1
changes HTF-derived indicator values; building the feature store before it means
every feature is generated from pre-Lever-1 numbers and the whole store must be
regenerated. Building it after means one regeneration instead of two.

Recommended order:

1. Both start. A does Lever 1. B does feature-store plumbing against current
   arrays.
2. A lands Lever 1, parity green.
3. B regenerates the feature store once on final values, then trains.

### 5.4 Merge protocol

- Each agent commits only its own paths.
- Neither agent amends the other's commits.
- One integration commit after both land, re-running the full §4.4 check.

---

## 6. Demo smoke test procedure

### 6.1 Current status: blocked on the IP whitelist

The demo smoke test is **implemented and ready**. It is not blocked by missing
code — it is blocked by Delta's IP whitelist on the demo API key, which is a
dashboard-side setting with no code equivalent.

Until that key's whitelist includes this machine's current outbound IP, the
signed read fails and **no order is sent**.

### 6.2 What the test does

`tools/demo_smoke_test.py`, run as a module:

```
python -m tools.demo_smoke_test --preflight-only    # no orders, checks auth
python -m tools.demo_smoke_test                     # full run
```

Full run, in order:

1. **Preflight** — a signed testnet read (wallet). Fails cleanly if the demo
   key's IP whitelist blocks this machine. **No order is sent.**
2. **Arm** — the execution layer in-process. Requires `AEGIS_EXEC_ARMED=1`, which
   is never written anywhere on disk. Builds the demo order manager with the
   risk gate — the same path real demo automation uses, not a test-only path.
3. **Place** — ONE 1-lot BTCUSD market order, client order id `AEGIS-SMOKE-*`,
   registered with the demo recorder as `AUTOMATED`.
4. **Close** — reduce-only market close.
5. **Poll** — until the close is detected, timeout 120 s.
6. **Verify** — the recorded row:
   - appears in the **learning feeds only**, never the manual trail;
   - `quantity == lots * lot_size`;
   - fees netted at the verified taker + GST rate.
7. **Disarm.** Every step prints `PASS`/`FAIL` with the real error on failure.

### 6.3 Procedure once the whitelist is off

1. Enable the whitelist entry for this machine's current outbound IP on the demo
   key in the Delta dashboard.
2. Run the preflight. Confirm `PASS` — it sends no order, so it is safe to retry.
3. If preflight passes, run the full test.
4. Confirm all seven steps print `PASS`, then confirm in the recorder that the
   `AEGIS-SMOKE-*` trade landed in the learning feed with
   `quantity == lots * lot_size` and fees netted at the taker+GST rate.
5. Confirm the money math on the recorded row: `gross_pnl` is the price
   difference times quantity; `pnl` is `gross_pnl - entry_fee - exit_fee`;
   `r_multiple` is `pnl / risk_amount`.

### 6.4 Scheduling

This test is minutes long, so per `docs/SCHEDULED_TASKS.md` it **does not need a
scheduled task** — it runs interactively. Only backtests, bulk ingests, model
training sweeps, and backfills over ~5 minutes go through the scheduler.

### 6.5 Safety

Demo account only. Requires the explicit arm flag, uses one lot, closes
immediately, never touches live keys. AEGIS still never places live orders
automatically.
