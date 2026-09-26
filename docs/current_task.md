# AEGIS — Current Task & Agent Handoff

**Read order for any agent starting here:** this file → `Progress.md` (what
shipped) → `Phases.md` (phase definitions/status) → `Rules.md` (hard rules) →
`docs/SCHEDULED_TASKS.md` (long-job protocol) → `docs/REAL_MONEY_READINESS.md`
(evidence gates) → `docs/ML_PIPELINE.md` (Phase 9 ML design) →
`docs/MAKER_ENTRY_EXPERIMENT.md` (the fee lever's pre-registered trial).

---

## Standing rules from the user (never violate)

1. **Keep these files updated every session:** `Progress.md`,
   `current_task.md`, `Phases.md`, `Decisions.md` (for significant
   engineering decisions), `Schema.md` (when record shapes change). Update
   them in the same change as the code, then commit locally.
2. **Commit locally to the main project folder
   (`E:\Project-Aegis 3.0 - Copy`), never push** to any remote.
3. **RAM discipline — 8 GB laptop:** never run the full test suite while a
   backtest round runs; test in small batches
   (`python -m pytest tests/test_x.py -q`). Heavy jobs only when no round
   is in flight (check `data/backtests/progress/`).
4. **Long jobs (>5 min) go to Windows scheduled tasks, never inside a
   session** — announce first per the protocol in
   `docs/SCHEDULED_TASKS.md` ("keep the laptop ON and PLUGGED IN until
   HH:MM").
5. **Paper trading stays as-is.** Demo trading is the separate automated
   testnet path with a hard manual/automated split: automated closes →
   learning feeds (`source=DEMO`); user's manual closes →
   `data/execution/demo_manual_trades.jsonl` only, **never** a learning feed.
6. **No real-money order path until the user's explicit ultimate
   permission.** Execution stays behind `AEGIS_EXEC_ARMED` and the risk
   gate; strategies have no path to `execution/` yet (Phases 12–13 gates in
   `docs/REAL_MONEY_READINESS.md`).
7. **Python stays the language of the whole stack** (Decisions.md
   2026-09-19). If a hot loop is slow, vectorize it in numpy/pandas — do
   not propose language rewrites. Research sweeps additionally use the
   numba-JIT kernel in `backtesting/fast_sweep.py` (equivalence-proved
   against the reference engine; ~10× faster warm, fallback is pure
   NumPy with identical results).
8. **Money math is per-symbol lot size** (BTC 0.001, ETH 0.01 from
   `config/instruments.py` — single source of truth; never duplicate maps).

## State as of 2026-09-26 (~22:00) — open-trades visibility + the deepest zero-trades root cause

OPERATOR: "open trades still not visible; balance fix worked; backtests
still slow." Findings, all verified against live data:

1. DEMO ORDERS WERE NEVER LOST. Testnet truth: 27 BTCUSD fills, latest
   21:03 IST (operator's manual orders). Invisibility was OUR routing:
   application.py's always-on block force-set execution mode to PAPER on
   every boot, clobbering the operator's DEMO selection -> DeltaService
   read positions from the LIVE account. FIXED: boot no longer touches
   the mode; the mode dropdown owns GUI reads and manual orders.

2. PAPER ACCRUAL NO LONGER FIGHTS THE MODE. paper_trading_service.
   automation_tick hardcoded the operator's mode into should_enter
   (which requires PAPER) -> sitting in DEMO/ANALYSIS killed accrual.
   PAPER_SYSTEM trades are mode-independent now (virtual account, per-
   symbol one-position rule, daily cap and kill switch still own risk).

3. POSITIONS PANEL SHOWS PAPER POSITIONS IN EVERY MODE + exchange rows
   in DEMO, tagged with a new Source column (PAPER/DEMO). position_
   service.py rewritten as the one owner of "what is an open position".

4. THE DEEPEST ZERO-TRADES ROOT CAUSE (found closing a correctness
   risk on fix 3): the decision engines' contract is position = dict
   or None, but the LIVE pipeline passed the positions LIST. An empty
   list is not-None -> action_engine's position branch locked the live
   action verdict to EXIT/HOLD/MONITOR — no entry verdict was EVER
   reachable live. Backtests pass None when flat (why they trade).
   Fixed in analysis_service.analyze (normalize list->first row/None)
   and hardened action_engine (if position:); pinned by
   tests/test_position_boundary.py. This is very plausibly THE reason
   the system never auto-traded live.

5. SPEED: contention is over (lock guard, b15a158); ETH swing ran at
   21-27 ms/candle solo. Remaining self-inflicted cost: candle_service
   persisted every refresh's candles synchronously (API 1.3 s + SQLite
   71 ms + JSON archive per tick) — now on a daemon thread. Legacy
   pre-existing failure noted: tests/test_backfill_trade_sizes.py
   (commit 1e1e54a4, not mine, left for its author).

NEXT AGENT: after the round completes, verdict all 8 legs into
docs/ROUND_CHANGES.md. Then watch the first PAPER positions appear in
the GUI positions panel (Source=PAPER) and the operator's demo fills
(Source=DEMO, mode=DEMO).

## State as of 2026-09-26 (~20:50) — dual-round collision root-caused + locked out

OPERATOR-REPORTED: round legs ~2x slower (52 min vs ~22), two legs running
at once. ROOT CAUSE (mine): I kicked a manual round at 18:53 and did NOT
account for the 19:55 AEGIS_BacktestRound scheduled fire — two full runner
chains interleaved on one 8 GB laptop (BTC swing measured 56.5 ms/candle
under contention vs 29.0 solo). FIXES:
1. Killed the manual chain's leftovers (its ETH swing + BTC scalp legs and
   runner bash processes); the scheduled round now runs SOLO and continues
   through all 8 legs (SOL/DOGE included).
2. run_round.sh now takes backtest_output/round.lock (pid-stamped) before
   starting; a second starter — scheduled OR manual — logs
   "round SKIPPED" and exits; stale locks (dead pid) are replaced. Guard
   proven against live/stale/no-lock states. This failure mode is closed.
3. Scanner liveness rows: quiet ticks were indistinguishable from a dead
   timer; every ~1h the rotation ledger now gets a LIVENESS row
   (tests/test_always_on_scanner.py, 3 green).

Also answered for the operator: app_heartbeat.json is written every 60 s
(HEARTBEAT_INTERVAL_MS) — the "30 s" shown is its AGE, not an expiry. The
20:42 app relaunch was the WATCHDOG doing its job (old instance died,
likely contention RAM pressure); the fresh instance (pid 6344) runs ALL
c1a8286 fixes: always-on paper automation + PAPER mode + 30s scanner +
close-to-tray. Docs relocation to docs/ was completed and committed
(78949ed) earlier tonight.

## State as of 2026-09-26 (late night, post-restart)

Repo-integrity repair committed as 78949ed: the planning docs now live
ONLY under docs/ (Progress.md, Decisions.md, current_task.md, Phases.md,
Rules.md, Schema.md, …) — root copies deleted in git AND on disk; README
re-pointed. The dormant-module trio (triple_barrier, bayesian_tracker,
touch_probability) is now tracked with its tests. Fixes from c1a8286
(zero-paper-trades, demo routing, close-to-tray, scanner dormancy) are
INTACT — nothing about them regressed; only the docs move was half-landed.

**Operator-visible state:** the running app (pid 3292, boot 18:59) predates
c1a8286 — it still runs the pre-fix scanner. A restart (any manual relaunch
or tomorrow's UptimeStart/wake fire) picks up the fixes; paper trades
should start accruing after that. Polymarket verdict delivered: 1,733
hourly snapshots since 09-23, ZERO consumers — collection continues (free),
wire-up as a trainer feature is a queued decision. Round log shows the
18:53 manual round's ETH swing leg was CUT by the 19:55 scheduled round's
start (same log file, two rounds interleaved) — the scheduled round is the
authoritative one and archives to data/backtests/output/.
NEXT AGENT: verdict the scheduled round's exports when "round complete"
appears; check whether the app was restarted since 21:00 and whether paper
positions opened (data/paper_trading/trades.jsonl + rotation_log.jsonl).

## State as of 2026-09-26 (night)

ONLOGON triggers REGISTERED (UptimeStart logon; Watchdog 5-min
indefinite + logon) — AEGIS now survives reboots without the operator.
Tonight's 8-leg round was kicked manually at 18:53 IST (operator pulled
it forward); it archives to data/backtests/output/26-09-2026_1955/ via
the dated-folder feature. NEXT AGENT: when the round completes
(~22:00 IST; round_log.txt "round complete"), read the archived exports
and verdict the moulded ETH cells + first SOL/DOGE cells, then append
the verdict to docs/ROUND_CHANGES.md (the new per-round changes ledger
the operator asked for). Triple-barrier weights live in the trainer
(barrier_coverage 0.951 on real rows); maker-trial events now carry
full geometry + rest_seconds — open items: Stage 0 paper bed has no
caller, Stage 1 tick-timeout vs Stage 0 bar-timeout not comparable,
report ATR is post-fill-window.

## State as of 2026-09-26 (evening)

Morning's keepalive + roster work shipped (see Progress 2026-09-26).
Then: the app crash-looped all afternoon — another session's misedit
left a SyntaxError in nightly_learning.py:285; the 5-min watchdog
dutifully relaunched a crashing app 3× (09:42–09:50Z log rows) until
the fix landed; app stable since 10:09Z. **Per-symbol moulding is in**
(config `params` blocks → StrategyEngine.apply_params, restore-then-
apply so the rotation scanner never leaks tuning between symbols;
ETH: MACD 1.6 ATR/2.5R, Donchian 34-channel/2.0/2.5R; pinned by
tests/test_symbol_params.py). **Dated round folders live:**
data/backtests/output/<dd-mm-yyyy_HHMM>/ archives every export with a
trade_ranking block (best/worst by pnl, exit-reason split); the
dataset_manifest deletion from the interrupted session was caught and
restored. docs/HOW_AEGIS_THINKS.md written (loop + all 10 judges).
Journal test pollution fixed: the tax-roundtrip test redirected to a
tmp journal and 5 TEST rows purged from the shared journal (chain
re-linked, 851 rows verified). NOTE for next agent: paper entries are
still 0 under always-on because the 15:39 app instance was launched
WITHOUT AEGIS_AUTOSTART/EXEC_ARMED (manual launch — the app never
arms itself by design); toolbar-arm it or let the scheduled/watchdog
launch carry the env. Test debt from commit 6a68ca4 repaired in
test_decay_engine.py (fixture below MIN_CELL_TRADES, symbol key
missing). SOL/DOGE first evidence cells land with tonight's round.

## State as of 2026-09-25 (late night)

Round verdict + systemic fix. Phase 15 readiness scorecard now renders
in the analytics panel (build_scorecard split from print_scorecard so
the GUI never prints; test_readiness_panel.py pins the contract). The
nightly round COMPLETED on the repaired roster: BTC legs net-positive
(scalp +12.52, swing +3.72), ETH legs negative (swing −8.90, scalp
−9.76) — same strategies win on BTC and lose on ETH, so SYMBOL is the discriminating dimension the
evidence stack was missing. Fixed end to end: evidence table,
regime-evidence layer, decay monitor, and the verdict tool now key
cells strategy|regime|symbol; StrategyEngine passes its symbol. Cell
verdicts on the fresh exports name MACD|EXPANSION|ETHUSD (n=55,
PF 0.45) and Donchian|EXPANSION|ETHUSD (n=73, PF 0.58) RETIRE while
their BTC twins KEEP — the per-symbol split is exactly the futures
work. Pre-existing stale engine fixtures in test_regime_evidence.py
repaired (fails on pristine HEAD too). 54 tests green across the
touched suites. Next run of the round: 2026-09-26 19:55 (verified).

## State as of 2026-09-25 (night)

Keepalive layer live: heartbeat file (60 s, verified pid 5812),
watchdog task every 5 min 06:00–22:00 (verified relaunch),
AEGIS_ALWAYS_ON puts scheduled launches in PAPER mode with paper
automation through the sanctioned services, and an in-app 01:45 daily
maintenance pass keeps the evidence chain fresh without a shutdown.
Watchdog standing down 23:00–06:00 preserves the nightly STOP
semantics. ONLOGON needs admin (denied) — DAILY+repeat substitutes;
if the operator approves elevation, register AEGIS_Watchdog with
/SC ONLOGON for true logon starts.

## State as of 2026-09-25 (evening)

All four fronts delivered. Verdicts EXECUTED: Pullback out of the
roster, Breakout repaired (3R target + corroboration floor ≥1; slice
A/B showed every baseline trade was uncorroborated — repaired slice
n=0; the 19:55 round re-tests on the full archive, already running on
the fixed code). Dormant modules ACTIVE: bayes.json +
touch_profile.json now written nightly. Uptime SCHEDULED:
AEGIS_UptimeStart 08:00 / AEGIS_UptimeStop 22:00 daily; autostart
arms through the sanctioned services only; stop-now poller closes
gracefully so nightly learning runs on shutdown. Scorecard SHIPPED:
`python -m tools.readiness_scorecard` → ETA to micro-live ~Feb 2027
at the historical 8/week rate; the levers to beat that are the uptime
pair now registered. Tests: 51+ across touched suites, all green.

Operator: check tomorrow morning that AEGIS_UptimeStart actually
launched the app at 08:00 (backtest_output/uptime_start.log), and
read the round outputs when tonight's run completes (~21:30).

## State as of 2026-09-25 (afternoon)

Verdict pass over the fresh round is DONE: Pullback RETIRE,
Breakout/MACD REPAIR, Donchian KEEP, ADX Pullback promising-but-small
(all losing cells in EXPANSION — real regime, detector verified).
Audit dead seams closed: `decision/automation_payload.py` now carries
`maker_entry` into the demo tick (integration-pinned), maker fill
detection is product-scoped, rests cancel on disarm. New GUI panel:
MAKER TRIAL (fill rate + gate verdict per strategy), fed from the
shared `decision/maker_evidence.py`. New layer: measured entry-
slippage distributions (`learning/entry_slippage.py`) wired into
`build_aegis_thresholds` (0 measured rows yet — waiting on demo
uptime). Demo accrual root cause: ZERO app activity since Sep 20;
doubling plan in docs/DATA_ACCRUAL_PLAN.md (scheduled uptime +
SOL/DOGE, specs verified vs Delta India API). Precision survey added
to docs/OUTSTANDING_WORK_PLAN.md (conformal, meta-labeling, quantile
hold-time, HMM regimes, purged K-fold).

Operator actions that only they can do: (1) actually run the app
daily — nothing accrues otherwise; (2) decide Pullback's retirement
and Breakout's repair; (3) set AEGIS_MAKER_ENTRY=1 when arming demo
for the trial.

## State as of 2026-09-24 (evening)

- **Two commits this session:** `ecaa50b` (trade-DB lifecycle: phantom
  twins stop being inserted, `reason` column persists, reconciled store,
  Bayesian Beta-posterior expectancy wired into the nightly chain) and
  `2ee3f75` (numba banned from the per-candle decision path + quiet-mode
  discard sink — the retention that killed a 93k-candle round at 95.9%).
- **Answer to "why do rounds take forever":** they don't. Live sampling
  of the running round: 4,200 candles in 75 s (18 ms/candle), BTC SWING
  ≈ 27 min end to end; per-candle cost flat from 3,000 to 6,000 candles;
  gc is 13%. The 12 h figure was wall clock with the laptop asleep. See
  Progress.md 2026-09-24 and Decisions.md for the two traps to avoid.
- **Round:** `AEGIS_BacktestRound` self-restarted at 19:55:31 after the
  07:35 run died at 95.9%; BTC SWING first, then ETH SWING (its
  `*_latest.json` is still 2026-09-20 and in the OLD export shape — the
  four exports are what to read next), then the two scalp launchers.
  Engine timing checkpoints now reach the launcher log.
- **Left uncommitted on purpose:** the operator's own edits in
  `docs/RESEARCH_NOTES_2026-09-21.txt` (inline approvals/requests) and
  `docs/INDIA_MARKET_PLAN.md`, plus their
  `backtesting/deflated_sharpe.py` dead-constant removal.
- **Intelligence accuracy:** Phase 10 verdicts now carry an
  `evidence_power` block (`c30f944`) — at 41 trades this store can only
  prove win-rate edges of ~22 points, which is why the raw 53% WR cell
  reads UNCERTAIN in the Bayesian layer.
- **Maker Stage 1 SHIPPED:** `app/services/maker_rest_service.py` runs
  the rest/replace loop off the demo tick behind `AEGIS_MAKER_ENTRY=1`
  (post-only rest → fill detect via the recorder poll → take-if-crossed
  at 0.25R → 12-tick timeout), every transition recorded to
  `data/execution/maker_events.jsonl`; `tools/maker_trial_report.py`
  prints fill rate + adverse selection per strategy. Also fixed en
  route: `demo_trading_service` registered entries with a
  non-existent `demo_trade_recorder` singleton — automated demo
  positions were never recorder-tracked; the correct `demo_recorder`
  is now used.
- **Open from the operator's list:** P0 full-suite test environment
  (C7 — collection works; the full RUN cannot be validated while a
  round holds the CPU, per the RAM rule), maker Stage 2 cost-model
  encoding once demo fills accrue.

## State as of 2026-09-23 (evening)

- **Round scheduled TONIGHT 22:30** on the fully vectorized data path
  (commit 866e690): projected ~11–12 min/launcher, ~1 h total (was
  37–52 min each). First SWING exports since Sep 20 expected by ~23:30 —
  read all four verdicts tomorrow morning. Laptop must stay awake
  until then (SCHEDULED_TASKS.md rules).
- **Demo tracking fixed + terminal simplified** (see Progress.md
  2026-09-23 entry): wallet mode-routing + fail-soft portfolio build
  (regression-tested), positions-panel QColor crash found before it
  ever fired, hero portfolio row (40px), strategy efficiency tracker
  panel wired via `PaperTradingEngine.strategy_efficiency()`, 12
  analysis panels unmounted from the terminal (files kept), two-column
  layout. docs/INDIA_MARKET_PLAN.md written (SOL→DOGE→Nifty50
  analyser-first plan, profit-triggered).
- **Test hygiene lesson**: the first draft of the efficiency test used
  the engine's default storage and polluted the production paper store
  with 18 toy rows (entry=100.0 flat, strategy FVG/MACD Momentum,
  2026-09-23T16:08/16:16Z timestamps) — store had no prior real rows,
  so it was truncated clean and the test rewritten to tmp_path storage.
  Never construct `PaperTradingEngine()` without `PaperTradeStorage(
  tmp_path / ...)` in tests.
- **Round exports landed overnight** (first complete round ever saved:
  BTC/ETH SCALP `*_latest.json` updated 2026-09-23) — verdict reading
  is the next open item.

## State as of 2026-09-21 (night)

- **Research imports shipped**: correlation tax (bound pre-verdict on
  real paper-store exposure after the adversarial pass found the
  original wiring unenforced; verdict-band demotion confirmed intended
  and pinned by tests), intraday volume periodicity (nightly
  profile + ML feature), and the equivalence-proved fast sweep kernel.
  First 2500-cell sensitivity map produced (stability 3.0%). Pending
  verdicts from the 22:00 round: fee wall, new ports' first trades,
  timing hotspot.
- **Demo smoke test PASSED end to end** (IP whitelist off): automated demo
  trade lands in the learning feeds with verified money math (quantity =
  lots × lot size, fees netted, source=DEMO). Four execution-layer bugs
  found and fixed on the way — market-entry safety-gate bypass, reduce-only
  close race, close-side inference on the bare-dict positions response, and
  the demo recorder crashing on hex fill ids (no demo close was ever being
  recorded). See the 2026-09-20 morning entry in `Progress.md`.
- **4-launcher round COMPLETE (09:58–16:23) and ALL FOUR LOST** — BTC
  swing wiped out (-100%, 561 trades, PF 0.35; Trend Following = 506 of
  the trades), ETH swing -68.9%, BTC scalp -16.2% with **fees (27.20)
  exceeding gross pnl (19.08)**, ETH scalp -38.6%. FVG was the only
  positive strategy (BTC scalp +2.50/60t). Full numbers and the timing
  investigation in the 2026-09-20 (evening) Progress.md entry.
- **The "~20 min per launcher" projection was never real** — actual 86–110
  min each. Known O(n²) suspects verified already fixed; residual 2–3×
  per-candle growth unlocated. `[timing]` checkpoints now print every 10k
  candles in the engine (diagnostics only); the next round locates the
  growth. No timing claim ships without a full-launcher reading
  (Decisions.md 2026-09-20).
- **Backtest engine vectorized, decision-equivalent** (A/B proved every
  decision row and trade identical). **BUT the "8.5× → ~20 min per
  launcher" claim did not survive the real round** — actual 86–110 min
  each; per-candle cost still varies 26–43+ ms with run position (see the
  timing bullet above and the evening Progress.md entry). The vectorization
  work stands; the projection habit was the failure. File list in the
  2026-09-20 Progress.md entry (`indicators/numpy_engine.py`,
  `indicators/series_engine.py`, engine + analysis service wiring,
  vectorized structure detectors, cached pause gate).
- **Phase 9 ML pipeline implemented and hardened** — `learning/model_trainer.py`
  (calibrated GBM, embargoed walk-forward, feature cap, permutation
  importance, null-model ship gate) + `learning/drift_monitor.py` (PSI
  verdicts → confidence multiplier). Design details in `docs/ML_PIPELINE.md`.
  First real run: 39 eligible rows, OOS AUC 0.714, correctly kept previous
  (n=4<30); after the 2026-09-20 hardening the 0.714 does not clear the
  null-model gate on that sample size. Next: surface model health in the
  analytics panel.
- Test suite green in batches (equivalence, indicators, decision,
  walk-forward, strategy quality, trade report). Two files
  (`test_position.py`, `test_wallet.py`) need live credentials — skip
  without `.env`.
- Demo smoke test (`tools/demo_smoke_test.py`) built but **blocked on the
  demo key's IP whitelist** — user must disable IP whitelisting at
  demo.delta.exchange (their IP rotates daily).

- **Research-validity Phase B advanced (2026-09-20):** baseline strategies
  (`backtesting/baselines.py`: buy_and_hold / no_trade / fee_only /
  simple_trend / random_entry, all deterministic, instruments.py costs)
  and bootstrap CIs (`backtesting/bootstrap.py`: expectancy CI,
  P(expectancy ≤ 0), strategy-vs-baseline probability, MIN_TRADES=20
  honesty gate) are delivered and tested. On one BTC 12k window the
  baselines read: buy_and_hold +0.76, no_trade 0.00, simple_trend -16.25,
  random_entry -17.20 vs AEGIS swing +1.90 — every yardstick beaten on
  that window. **WIRING DONE 2026-09-20 (Phase C pass):** every launcher
  now calls `print_research_report(result, candles, symbol)` — baselines
  on the engine's 1500-candle tail + bootstrap 95% expectancy CI print in
  the log, and both land in the run export (`research`, `expectancy_ci`)
  and the experiment registry (`net_expectancy_positive` p-claim).
- **Research-validity Phase C delivered (2026-09-20):** parameter
  sensitivity maps (`backtesting/sensitivity.py`, 5x5 ATR x TP grid with
  per-cell PSR, best-cell DSR, stability share), deflated Sharpe ratio
  (`backtesting/deflated_sharpe.py`, per-trade PSR/DSR per Bailey & Lopez
  de Prado, never annualized), and the multiple-testing audit
  (`backtesting/multiple_testing.py`, Benjamini-Hochberg + Bonferroni over
  the experiment registry family — every run auto-registers its
  `net_expectancy_positive` claim). Phase C items 4 (strategy decay
  monitoring) and 5 (external publication comparison) remain.
- **CRITICAL BUG FIXED (late 2026-09-20): the system had silently stopped
  trading.** `MarketState.calculate` compared `regime == "TRENDING"` but the
  classifier emits `TRENDING_BULL/TRENDING_BEAR` → ~every candle mapped to
  TRANSITION → the geometry session's TRANSITION ban blocked all entries
  (0 trades at every archive offset). Also fixed: regime priority (RANGING
  now outranks CHOCH/TRANSITION — a range flip is noise, not a regime
  change), swing stops re-anchored to the 15m chart (new
  `decision/risk/swing_geometry.py`, 2.0×ATR15m, 2.5R target), and a new
  fee-to-risk wall (`decision/risk/fee_wall.py`, rejects entries whose
  round-trip fees exceed 25% of the stop distance). Census after fix:
  TRENDING_BULL 41.8% / TRENDING_BEAR 40.0% / RANGING 18.2%. Post-fix
  slices show trades flowing again (swing +1.90/3t on one window, -4.29/8t
  on another — samples too small for verdicts). **The next scheduled round
  is the real test.**

## Next steps, in priority order

0. **Decay + roster research stage complete 2026-09-21 (later):**
   `learning/decay_monitor.py` tracks rolling per-cell edge health
   nightly (FADING/WATCH verdicts, `{latest, history}`) and
   `decision/decay_gate.py` damps fading cells (third dampen-only
   layer under the halving guardrail; engine rescale extracted into
   `StrategyEngine._apply_dampen`). First real scan flagged
   Trend Following|TRENDING_BULL FADING — validates the monitor.
   Two research-candidate ports added (Squeeze Breakout — first
   consumer of the orphaned bollinger payload; ADX Pullback — Wilder
   ADX+DI trend-strength gate); legacy roster untouched; both
   INSUFFICIENT_EVIDENCE by design. `tools/strategy_probe.py` is the
   permanent per-strategy census. **Next:** the scheduled round is
   now ALSO the first data for the new ports and the first chance for
   decay to act on live-produced rows; run the probe on the round's
   windows for per-strategy census context before verdicts.

0. **Stage complete 2026-09-21:** regime-evidence multiplier wired
   (dampen-only, combined ML+evidence floor = never below half),
   Model Health panel live (phase 14), accrual plan measured
   (`docs/DATA_ACCRUAL_PLAN.md` — 9.1 rows/week; row production is
   the bottleneck). **RE-AUDITED 2026-09-21 22:05: the 9.1/week
   average was a one-day legacy backfill, not a rate — true recent
   rate ~1.3/week, demo loop has produced 2 rows ever, 80% of rows
   are retired Trend Following, 2 are SMOKE_TEST pollution. Fix
   demo-loop throughput/uptime FIRST; see the plan's re-audit
   section.** **Round scheduled: AEGIS_BacktestRound tonight
   22:00, summary 04:45 — laptop ON and PLUGGED IN until ~05:00.**
   Next session: read the round verdict (fee wall, new strategies,
   timing hotspot) and the per-strategy gates on fresh evidence.

0. **ML stage (2026-09-20):** P(profitable) is wired into the decision
   path via `decision/confidence_ai.py` — dampen-only, drift-capped,
   fail-open, verified no-op until the ship gate passes. Nightly now
   runs the drift check (verdict DRIFTED on the current store — the
   39-row sample is too small and shifting; exactly what it should
   say). **Next:** accrue labeled paper/demo rows (hundreds needed);
   the model earns weight only by passing ship gates on real volume.

0. **Strategy roster evidence pass (2026-09-20):** pre-registered gates
   (`decision/strategy_gates.py`) delivered; Trend Following + ATR
   Squeeze retired and removed, MACD Momentum (freqtrade port) +
   Donchian Breakout (turtle port) added; FVG's fee-share repair
   (fee wall) awaits the next round; warm-up crash in
   `adaptive_take_profit` fixed. **Next:** schedule the instrumented
   round — it is simultaneously the fee-wall test, the new-strategy
   test, and the `[timing]` hotspot reading.

0. **Research-validity foundations now delivered:** Phase A/B/C ordering is
   documented; purged/embargoed fold evaluation and deterministic Monte Carlo
   trade-order analysis are integrated into backtest research reports.
   Next implementation order is dataset manifests/experiment registry,
   explicit baselines, then bootstrap intervals.

1. **Round evidence refresh (round COMPLETE — ready now):** update
   `docs/REAL_MONEY_READINESS.md`'s evidence snapshot with this round's
   verdicts (all four launchers negative — nothing is closer to trusted
   after this round), write the round loss analysis (Trend Following is
   the swing-mode contributor; fee wall is the scalp-mode contributor),
   and dump `backtest_output\round_summary.txt`. NOTE: the old-geometry
   baseline snapshot `BTCUSD_SCALP_baseline_old_geometry_2026-09-18.json`
   is missing from `data/backtests/` — regenerate it or fix the pointer
   before claiming geometry before/after. Then schedule ONE instrumented
   round (see below) and read the `[timing]` checkpoints.
2. ~~**Implement the nightly ML trainer**~~ — **DONE 2026-09-20**
   (`learning/model_trainer.py` + nightly wiring). First real run: 39
   eligible rows, OOS AUC 0.714, correctly kept previous (n=4<30).
   Next: surface model health in the analytics panel (last train time,
   OOS AUC, per-bucket realized win rates, kept-vs-updated verdict).
3. **Phase 10 cuts shipped** (planned-vs-achieved R/R, exit efficiency,
   fee drag, drawdown/streak, symbol/timeframe/session cuts).
   **Next:** per-symbol/timeframe trust refinement if any cut shows a
   large, stable divergence.
4. ~~**Demo smoke test once IP whitelist is off**~~ — **DONE 2026-09-20
   morning** (passed end to end, money math verified; see Progress.md).
5. **Maker-entry experiment (new, low cost):** strategies that wait at
   levels (FVG, Pullback, Order Block) could rest limit orders instead
   of taking — ~30% round-trip fee reduction. Verify Delta's maker tier
   on the fee page, then measure fill quality on demo (the recorder now
   works end to end, so this is cheap evidence).
6. **Ongoing:** keep accumulating learning samples (three sources:
   SIGNAL, PAPER, DEMO-automated) until per-strategy|regime groups hit
   the 30-trade minimum; the ML trainer's nightly verdict moves from
   "kept" to "updated" only when the ship gates clear.

## Known traps (learned the hard way)

- The `.freebuff/worktrees/...` copy is a **stale mirror** — always work in
  `E:\Project-Aegis 3.0 - Copy` and verify file paths before editing.
- `.md` files in this repo have CRLF endings; if a string replace misses,
  edit via a small Python script instead of fighting exact-match tools.
- Sessions/restarts kill in-session long runs (twice). Scheduled tasks only.
- Decision-equivalence claims need a full-pipeline A/B, not just unit
  equivalence — the A/B caught a real HTF indexing bug unit tests missed.

## Current state (2026-09-22 23:05, post 88b6724)

- Round `AEGIS_BacktestRound` moved to **01:00 Sep 23** (23:00 was too
  close to the vectorization work); `AEGIS_PolymarketSnapshot` hourly.
- Report now prints max_drawdown + break-even WR in the COST HEADLINE.
- ADX Pullback Wilder kernels vectorized (numba JIT, equivalence-proven
  vs the original loops, pinned in test_research_ports.py); ~16 min
  saved per 86k launcher. aggregate_5m reduceat attempt measured slower
  and reverted (docstring records the real lever: engine agg tables →
  scalp_levels).
- Reading the round tomorrow: the four `*_latest.json` exports +
  `backtest_output/round_log.txt` exit codes. Judge MACD's shorts and
  FVG's WR against the Sep 20/21 ledger; the alpha/trade line says
  whether expectancy is skill or window drift.
- User's own edit: `backtesting/deflated_sharpe.py` (dead constant
  removed) — left uncommitted, theirs to keep or discard.
