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

## State as of 2026-09-20 (commit `ef1abe4`)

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

1. **Re-run the 4-launcher backtest round on the fast engine** (scheduled
   task per the protocol; ~1.5 h now, not 7 h). Then update
   `docs/REAL_MONEY_READINESS.md`'s evidence snapshot with new sample
   counts/verdicts and the `AEGIS_RoundSummary` dump.
2. **Implement the nightly ML trainer per `docs/ML_PIPELINE.md`:**
   feature builder from `learning/records/` + `decision_context.jsonl`
   join, calibrated `HistGradientBoostingClassifier`, time-fold
   walk-forward evaluation, gates, model save-or-keep under
   `data/learning/model/`, wired into `app/services/nightly_learning.py`
   after stats. Tests required.
3. **Surface model health in the analytics panel:** last train time, OOS
   AUC, per-bucket realized win rates, kept-vs-updated verdict.
4. **Demo smoke test once IP whitelist is off** — verifies the full
   automated demo path and money math end to end.
5. **Scalp fee-wall fix:** after step 1 re-baselines current geometry,
   apply the 5m mini-swing SL/TP proposal from `docs/SCALP_FEE_REDESIGN.md`
   and re-run the fee-geometry model to confirm.
6. **Ongoing:** keep accumulating learning samples (three sources:
   SIGNAL, PAPER, DEMO-automated) until per-strategy|regime groups hit the
   30-trade minimum (Trend Following|TRENDING_BULL closest at 26/30).

## Known traps (learned the hard way)

- The `.freebuff/worktrees/...` copy is a **stale mirror** — always work in
  `E:\Project-Aegis 3.0 - Copy` and verify file paths before editing.
- `.md` files in this repo have CRLF endings; if a string replace misses,
  edit via a small Python script instead of fighting exact-match tools.
- Sessions/restarts kill in-session long runs (twice). Scheduled tasks only.
- Decision-equivalence claims need a full-pipeline A/B, not just unit
  equivalence — the A/B caught a real HTF indexing bug unit tests missed.
