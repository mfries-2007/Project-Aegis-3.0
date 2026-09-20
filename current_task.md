# AEGIS — Current Task & Agent Handoff

**Read order for any agent starting here:** this file → `Progress.md` (what
shipped) → `Phases.md` (phase definitions/status) → `Rules.md` (hard rules) →
`docs/SCHEDULED_TASKS.md` (long-job protocol) → `docs/REAL_MONEY_READINESS.md`
(evidence gates) → `docs/ML_PIPELINE.md` (Phase 9 ML design).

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
   not propose language rewrites.
8. **Money math is per-symbol lot size** (BTC 0.001, ETH 0.01 from
   `config/instruments.py` — single source of truth; never duplicate maps).

## State as of 2026-09-20 (morning)

- **Demo smoke test PASSED end to end** (IP whitelist off): automated demo
  trade lands in the learning feeds with verified money math (quantity =
  lots × lot size, fees netted, source=DEMO). Four execution-layer bugs
  found and fixed on the way — market-entry safety-gate bypass, reduce-only
  close race, close-side inference on the bare-dict positions response, and
  the demo recorder crashing on hex fill ids (no demo close was ever being
  recorded). See the 2026-09-20 morning entry in `Progress.md`.
- **Backtest round re-running on the fast engine** (started 09:58, BTC
  swing first; ~20 min per launcher, ~1.5 h total). Check with
  `backtest_status.bat`; the round summary lands in
  `backtest_output\round_summary.txt` via `AEGIS_RoundSummary`.
- **Backtest engine vectorized, 8.5× faster, decision-equivalent** (A/B
  proved every decision row and trade identical). 86k-candle run:
  ~175 min → ~20 min per launcher; 4-launcher round ~12 h → **~1.5 h**.
  See the 2026-09-20 entry in `Progress.md` for the file list
  (`indicators/numpy_engine.py`, `indicators/series_engine.py`, engine +
  analysis service wiring, vectorized structure detectors, cached pause
  gate).
- **Phase 9 ML pipeline designed** — `docs/ML_PIPELINE.md`: features from
  learning records (entry-time only, leakage rules), calibrated
  gradient-boosted classifier → P(profitable), time-based walk-forward with
  ship gates (OOS AUC > 0.55, EV > 0 at P ≥ 0.6, n ≥ 30), nightly
  save-or-keep. **Design only — not implemented yet.**
- Test suite green in batches (equivalence, indicators, decision,
  walk-forward, strategy quality, trade report). Two files
  (`test_position.py`, `test_wallet.py`) need live credentials — skip
  without `.env`.
- Demo smoke test (`tools/demo_smoke_test.py`) built but **blocked on the
  demo key's IP whitelist** — user must disable IP whitelisting at
  demo.delta.exchange (their IP rotates daily).

## Next steps, in priority order

1. **Round evidence refresh (RUNNING — in-flight round):** when the
   4-launcher round completes, update `docs/REAL_MONEY_READINESS.md`'s
   evidence snapshot with new sample counts/verdicts, write the round
   loss analysis (strategy×regime contributors), and dump
   `backtest_output\round_summary.txt`. NOTE: today's scalp geometry
   change (`decision/risk/scalp_geometry.py`) will apply to any
   launcher started after the edit; the old-geometry BTC scalp export
   is snapshotted at
   `data/backtests/BTCUSD_SCALP_baseline_old_geometry_2026-09-18.json`
   for the before/after comparison. Then schedule a fresh round on the
   new geometry per the protocol and compare.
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
