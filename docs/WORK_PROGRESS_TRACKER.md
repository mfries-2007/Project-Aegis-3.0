# Work progress tracker — real-money obstruction lists

**Purpose:** one place that says how much of each list is done, what remains,
and when each state was recorded. Updated **every working session**; entries
are append-only (new dated block at the top, never rewritten).

**How to read:** ✅ done (with the date it closed) · 🔄 in progress ·
⏳ blocked (owner named) · ❌ not started.

---

## 2026-10-18 — session log

### Closed today
| Item | What happened |
|---|---|
| **P0.1 duplicate rows** | `tools/dedupe_trade_ledger` re-run: **49→49, 0 removed, exit 0** — feed confirmed clean (cause was fixed 2026-10-13; today is the verification). |
| **P0.2 (auto part)** | `tools/reconcile_trades_db` exit 0: archived 14 decidable phantom twins + 1 re-close; store 91→76 closed rows. The 5 price-sharing clusters were **not** touched (standing rule: tools never delete them). |
| **P0.2 (operator adjudication)** | Sheet issued **and applied** (`docs/P0_2_ADJUDICATION_SHEET_2026_10_18.md`, operator approved "Apply recommended"): `tools/adjudicate_p0_clusters.py` archived ids 106, 107, 108, 110 (+211.70 phantom PnL out of evidence) with provenance + backup `data/aegis.db.pre_p0_adjudication`; store 76→72 closed; reconcile re-run **ambiguous 5 → 3**, the 3 remaining being the adjudicated keep-both clusters (58/59, 105/114, 112/113). Re-run of the tool refuses fail-closed (exit 1). **P0.2 CLOSED.** |
| **P2.7 full testnet rehearsal** | **PASS 11/11, exit 0** — place → lookup → cancel → market open → venue-reported position → both bracket exits RESTING → sweep → reduce-only close → venue flat → deadman create/ack/stop. Two rehearsal-script defects found and fixed (`tools/rehearse_testnet.py`: stop and entry prices not snapped to the tick grid; the risk gate correctly refused them). |
| **P2.5 deadman (testnet proof)** | Heartbeat create → acknowledge → stop passed end-to-end inside the rehearsal. (Live endpoint still unverified.) |
| **P2.8 reconcile end-to-end** | Ran against the real store + feed this session, exit 0. |
| **Dispatch item 1 — IP allowlist** | Preflight **7/7, exit 0**; `authenticated_api` OK. The `154.84.214.29` blocker no longer reproduces. |
| **Dispatch item 4 — momentum re-validation** | Regenerated XRP SWING export: **momentum FAILS** (PF 0.958, net −1.14); only Order Block positive (PF 1.134). Decision recorded: first live route must NOT be momentum. |
| **WS1 throughput criterion** | Re-measured: XRPUSD SWING `execution_ready` on **4 separate days** (10-11, 12, 16, 17; stride 4, 10k candles) — criterion #1 **MET**. DOGE SWING measured 2 days (earlier 3-day claim did not reproduce). |
| **CI gate files tracked** | `tools/secret_scan.py`, `tools/requirements_pinned.py`, `tools/verify_run_export.py`, `tools/accrual_dashboard.py`, `tools/target_geometry_sweep.py` added to version control — fresh-checkout CI and `test_untracked_reachability` fixed (18/18 green). |
| **Three-key docs discrepancy** | `docs/P0_RECONCILIATION_2026_10_15.md` corrected: third key is `AEGIS_EXEC_ARMED=1` + in-process `arm()`, not an "operator config file". |
| **Operator pack** | `docs/OPERATOR_PACK_DRAFT_2026_10_18.md` completed with measured evidence: seed/caps/stop-rules table, corrected WS1/WS2 status, §Measured status, naming-hazard note for §J. |
| **P2.6 prod product-ID + latency probe (Go/No-Go criterion #3)** | Re-run **2026-10-18** `python -X utf8 -m tools.prod_product_probe`: **all 6 roster ids + specs match production**, latency **1318.9 ms**, **exit 0**. |

### Still open after today
| Item | Owner | Note |
|---|---|---|
| P1.4 learning rows 91/200 | accrual | uptime-bound; loops running |
| P1.5 trainer ship gate KEEP | research | OOS AUC 0.426 < 0.55 — correctly closed; do not ship |
| P1.6 evidence cells 0/40 | research | needs rows |
| P1.7 entry supply (`strategy_no_setup` ~94%) | research | root cause of rejected ticks; the floor is a consequence, not the gate |
| M1 cell validity | research | **0 of 4 cells pass on regenerated exports (2026-10-18)** — full table in master row 1.2. Open until a cell clears P ≤ 0.20 / n ≥ 30; demo accrual (`--require-positive`) refuses every cell meanwhile |
| P2.5 deadman live endpoint | operator/rehearsal | testnet proven today; production endpoint still unverified |
| P3.2 Go/No-Go review | ✅ **SIGNED 2026-10-18** (early, by operator instruction) | §J recorded in `OPERATOR_PACK_2026_10_15.md` + `Phases.md` deviation note + `config/exec_policy.py` flip comment: GO with recorded deviation, manual-confirm, $50 seed, 5% daily / 3-loss cap pair. `LIVE_ALLOWED=True` (one of three keys). |
| P3.5 daily rhythm | operator | informal |
| External: Delta key rotation + purge `f06c438` | **operator** | runbook `docs/CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md` |
| External: India DNS / demo-key whitelist OFF | operator | |

---

## Master status by list (state as of 2026-10-18)

### P0 — Safety and truth: **✅ ALL CLOSED 2026-10-18**
| # | Item | State | Closed / evidence |
|---|---|---|---|
| 0.1 | Ledger duplicate rows | ✅ | cause fixed 2026-10-13; **verified clean 2026-10-18** (0 removed, exit 0) |
| 0.2 | Phantom / unit-mismatched rows | ✅ | **closed 2026-10-18** — auto part (14 archived + 1 deduped) + operator adjudication applied (4 rows archived, `tools/adjudicate_p0_clusters.py`); sheet `docs/P0_2_ADJUDICATION_SHEET_2026_10_18.md`; 3 remaining price-flagged clusters are adjudicated keeps |
| 0.3 | 3-loss stop counts real trades | ✅ | 2026-10-13, drilled |
| 0.4 | Daily drawdown cap | ✅ | persists restarts (`test_autopilot_risk_persistence`) |
| 0.5 | Kill switch | ✅ | drill both halves 2026-10-16 (14 checks, venue-proven); re-verified 2026-10-18 (file absent, `-k kill_switch` green) |
| 0.6 | Stale testnet legs | ✅ | flattened 2026-10-16/17; re-flattened 2026-10-18 (order 2175650478), venue 0 positions / 0 orders verified |
| 0.7 | Feed-flap guard | ✅ | 2026-10-14/15, `DEFAULT_MAX_STALE_SECONDS == 300` pinned |
| 0.8 | Three-key live activation | ✅ | property asserted by test 2026-10-15; docs discrepancy corrected 2026-10-16/18 |

### P1 — Correctness / throughput
| # | Item | State | Evidence / date |
|---|---|---|---|
| 1.1 | `execution_ready` ≥3 separate days | ✅ | **met 2026-10-18** — XRP SWING 4 days (5 ticks, stride 4, 10k candles) |
| 1.2 | Cell validity M1 (P≤0.20, n≥30) | ❌ **0 of 4 after full regeneration (2026-10-18)** | All four `*_latest.json` regenerated today (all launchers exit 0, ~152k-candle DOGE windows): XRP SWING exp −0.0719 / P 0.5694 / n 37; XRP SCALP −0.4247 / 0.7812 / 43; DOGE SWING +0.0571 / 0.2878 / 88; DOGE SCALP +0.0497 / 0.2921 / 127. **No cell passes.** Consequence: `--require-positive` refuses every cell until a future export clears the bar (the bar is not lowered — standing rule). |
| 1.3 | `_cell_export_positive` bar | ✅ | 2026-10-14, `test_cell_export_bar` 24 passed |
| 1.4 | Learning rows 91/200 | 🔄 | accrual-bound (loops running) |
| 1.5 | Trainer ship gate | ⏳ closed by design | KEEP (OOS AUC 0.426 < 0.55) |
| 1.6 | Evidence cells at bar 0/40 | ⏳ | needs rows |
| 1.7 | Entry supply / `strategy_no_setup` | ❌ **quantified 2026-10-18; recommendation: ACCEPT low frequency for the micro-pilot** | Week window (10k candles, 1238 ticks, MTF production parity, exit 0): **94.0% no strategy direction**, 6.0% had direction but died at the floor — and all 70 of those are graded NO TRADE, so **floor 40 would yield 63 valid / 0 ready** (floor is provably not the lever); ~5 ready ticks / 7 days at stride 4. Adding a strategy requires the four-step validation — so low frequency was accepted for Option B, **but 2026-10-18 evening found a legitimate supply path (see row below)**. |
| 1.7b | Entry-supply root causes + change candidate | ✅ **closed 2026-10-18 (late)**: FVG enable validated and REVERTED — see changelog. FVG measured dead at the decision-layer confidence wall too (composite p50 52 < 70, 0 GOOD verdicts, 619-tick diagnostic): no engine bug; the blocker is the same composite-confidence starvation as every strategy. | Earlier diagnosis (2026-10-18 evening) — `tools/entry_supply_probe` (exit 0, snapshot `data/execution/entry_supply_snapshot_xrp_10k.json`, log `data/execution/entry_supply_probe_2026_10_18.log`): tape ATR p50 0.00096 sits **below Momentums 0.0015 floor on 80% of ticks**; breakout detector fired **0** times (XRP Breakout dead, 0 valid); fresh unmitigated OB supply only 9.3% of ticks (53% of rejections = "already mitigated"); Donchian inside-channel 88.9% + fee wall → 0 valid. **FVG (not enabled for XRP SWING) produces 358 valid signals/week (14.5%), confidence p50 95** — more than all three enabled strategies combined — and is the librarys only measured post-fee positive cell. Candidate change: enable FVG for XRPUSD SWING, then the four-step validation (export → walk-forward → M1 P≤0.20/n≥30 → fee share ≤25%) before config moves. Momentum MIN_ATR sweep (0.0015→0.0010 = 267→692 valid) is a weaker second candidate — the floor encodes the measured winner profile. |
| 1.8 | DOGE sign instability (corpus vs engine) | 🔄 **reconciled 2026-10-18 — window-length artifact, not a sign dispute** | Corpus +0.0721 vs regenerated engine export on the 152k-candle window: **+0.0571, positive sign** (OOS 2/3 folds positive); the old −0.1459 was a 30-day slice. Still not routable: P(exp≤0) 0.2878 > 0.20 — DOGE SWING stays out until P clears. |
| 1.9 | SCALP fee gates (44.7% / 134.6% vs 25% ceiling) | ✅ **enforced 2026-10-18** | Pack §C keeps XRP SCALP and DOGE SCALP out of the live candidate allowlist until BOTH the statistical (M1) and fee (≤25%) gates pass; XRP SCALP also fails M1 outright (−0.4247). Enforcement is the allowlist code, not convention. |

### P2 — Engineering
| # | Item | State | Date |
|---|---|---|---|
| 2.1 | Bracket leg product_id/tick guards | ✅ **venue-proven 2026-10-18** | unit tests 2026-10-15; exit bodies carry `product_id` (`execution/order_manager.py` lines 573/593/603); rehearsal rested both exits on an OPEN position (take_profit 2175650489, stop_loss 2175650490) — venue acceptance on a real position, superseding the 2026-09-18 flat-leg caveat |
| 2.2 | Single liquidation predicate | ✅ | 2026-10-15 |
| 2.5 | Deadman wiring + testnet proof | ✅ **live endpoint verified 2026-10-18** | wiring done; testnet create/ack/stop passed 2026-10-18; **production `GET /v2/heartbeat` answers `{"success": true, "result": []}` with live keys** (the old guessed `/v2/heartbeats` 404s, as on testnet). Create/acknowledge/disable on production remains a go-live-day operator action. |
| 2.6 | Prod product-ID + latency probe | ✅ | **re-run 2026-10-18**: 6/6 roster ids + specs match prod, latency 1318.9 ms, exit 0 (criterion #3 met fresh) |
| 2.7 | Full testnet rehearsal, final config | ✅ | **PASS 11/11 2026-10-18** (2 script defects fixed en route) |
| 2.8 | Round-results → ledger reconcile end-to-end | ✅ | ran exit 0 **2026-10-18** |

### P3 — Governance
| # | Item | State | Date |
|---|---|---|---|
| 3.1 | Operator pack | ✅ written / ⏳ unsigned | `OPERATOR_PACK_2026_10_15.md` + draft completed **2026-10-18**; §J signature open |
| 3.2 | Go/No-Go review + signature | ⏳ | scheduled **2026-10-26** |
| 3.3 | Kill-switch drill + 3-loss + daily-cap audited | ✅ | 2026-10-16/18 |
| 3.4 | Both demo loops 24/7 | ✅ | running |
| 3.5 | Daily rhythm | 🔄 | informal |

### External — operator/venue
| Item | State |
|---|---|
| Delta key rotation + history purge (`f06c438`) | ⏳ operator, runbook exists |
| `api.india.delta.exchange` DNS + demo whitelist OFF | ⏳ operator |
| Go/No-Go signature (a)(b)(c) | ⏳ operator, 2026-10-26 |

---

## Session changelog (append new blocks at top)

- **2026-10-22 (§4.2 stress lines measured on all five cells — zero UNMEASURED)** — The 10-20/21 machinery completed its campaign: **five cells, 15 stress passes, all exit=0**, log `data/reports/stress_42_chain_2026_10_21.log`, one engine serialised on the machine lock throughout (wave-1 chain → ETH follower queued on the lock claimed it between cells, so the remaining three refused EngineBusy rather than double-running → wave-2 re-ran them behind ETH; the refusals were the lock working, not failures). **Every sidecar verified**: `baseline_matches_export: true` and `candle_hash` == export `dataset_manifest` — the first XRP run's sidecar was stale-form from the pre-fix process and was re-run, exactly as the evaluator's message instructed. **L8/L9 results — only ETH SWING passes both** (fees 1.2770, delay 1.5920); XRP SWING 0.8900/0.9769, XRP SCALP 0.5571/0.6242, DOGE SWING 0.7672/0.8182, DOGE SCALP 0.9158/0.9612 all FAIL. **L11 measured on all five at registry trials=142 — all FAIL** (proxy best-of-N 1.0000, DSR EDGE NOT ESTABLISHED). **Evaluator: 0/5 ELIGIBLE with every line measured** — the Oct-20 report's three UNMEASURED lines are now measured FAIL/PASS values, bar not lowered. Report regenerated: `data/reports/section_42_baseline_2026_10_22.md` (supersedes `section_42_baseline_2026_10_20.md`; cell exports were regenerated since Oct-20 — XRP SWING now n=33, PF 0.9886). Verification: **63 tests green** (`test_stress_42` + `test_section_42_eval` + `test_backtest_stress` + `test_deflated_sharpe` + `test_export_window`), `core.syntax_verify` **336/336 clean**. Go/No-Go #1 criterion 1 stays **NO**, now on complete rather than partial evidence.
- **2026-10-20/21 (§4.2 L8/L9/L11 limitations closed — stress engine, window reconstruction, true-trial DSR)** — The three UNMEASURED lines owed since the Oct-21 baseline matrix now have real machinery. **(1) Engine stress knobs** (`backtesting/backtest_engine.py`, runner passthrough): `fee_multiplier` (pricing-only — the decision layer's fee wall still prices nominally and never re-admits), `slippage_ticks` (both fills slide one tick against the trader at open/close; stop/target hit tests unchanged), `signal_delay` (decisions apply N candles late, filling at the LATE candle's close with the signal's absolute levels; resting exits not delayed). All default identity — 203 engine-touching tests green, `tests/test_backtest_stress.py` (9) pins identity byte-equality + each knob. **(2) `tools/export_window.py`**: reconstructs an export's exact candle window from `dataset_manifest.candle_hash` — whole-archive/prefix/suffix fast paths plus a bounded trade+created_at-anchored interior search (~20 ms/candidate via verified substring hashing; the 470 ms/candidate naive cost made that search impossible before). All four baseline cells reconstruct (XRP's 43,201-bar 30d window in 30 s). **(3) `tools/stress_42.py`**: baseline + fees×1.5+1-tick + 1-candle-delay passes on the verified window; writes `<export>.stress_42.json`; the baseline must REPRODUCE the export's PF at 4dp or the sidecar omits `stress_42` (code drift records, never masquerades). **(4) Evaluator** (`tools/section_42_eval.py`): L8/L9 merge the sidecar (stale-window/unmeasured sidecars refused, export's own block wins); **L11 now recomputes the DSR at the registry's true trial count** (`expected_max_sharpe(n_trials=...)` — SR0 from the grid's dispersion, best cell re-run on the verified window for fresh moments) instead of staying UNMEASURED — XRP SWING L11 is now a measured **FAIL** (proxy best-of-N=1.0000 > 0.25 at 140 trials, DSR EDGE NOT ESTABLISHED). **Two real bugs found and fixed while testing it**: the evaluator's verdict check only recognised "ESTABLISHED", so the REAL surviving verdict "EDGE SURVIVES DEFLATION" (deflated_sharpe's own vocabulary) failed the line; and zero-Sharpe grid cells were dropped from the dispersion sample as falsy. Abstention policy union-merge (earlier this session): BTC A5 now measured (1,615 bars), 4 builder + 32/32 gate tests green. XRP stress run in flight (`data/reports/stress_42_xrp_2026_10_20.log`, engine lock held by pid 42468); DOGE/ETH cells queued behind it — each is 3 × 172k-candle passes.
- **2026-10-18 (late night — 100x cap in force, preflight EXIT 0, fee-wall measured)** — Operator instruction (standing until funding goal): **`RiskLimits.max_leverage` 1.0 -> 100.0** under lock with the measured record in `docs/LEVERAGE_DEVIATION_100X_2026_10_18.md` (live equity $0.849; at the old cap margin==notional refused every trade — 90/90 ticks). One test fixed to pin the cap explicitly instead of the default; **audit false positive found and fixed**: `tools/risk_gate_audit.py` now follows one-level delegation (`place_bracket_order` forwards to `attach_protective_exits`, which carries gate+safety — verified); suite 152/152 green. **Preflight go-live sequence EXIT 0, all four steps PASS** with the three env keys set — after fixing a real runbook bug (wallet payload is a dict, not rows; step 2 crashed on first gate-open run). **Fee wall measured under scalper offer (0.059% round trip)**: cell flips **negative -> positive** (exp −0.0684 -> **+0.0541**, net −2.53 -> **+2.00**, fees 11.43 -> 6.51, fee share 124.86% -> 74.08%; OB PF 1.14 -> 1.23) but **M1 still fails** (P 0.4545 > 0.20; fee share 74% > 25%; OOS 1/3). Offer export saved as `data/backtests/XRPUSD_SWING_scalper_offer_2026_10_18.json`; baseline restored to `*_latest.json`. Phases.md + pack §J amended with the leverage pointer.
- **2026-10-18 (night — $0.80 feasibility, P2.5 live endpoint, FVG conclusion corrected)** — Operator states actual balance **$0.80** (not the signed $50): lot-grid arithmetic (`tools/one_dollar_feasibility`, exit 0) shows the cheapest 1-lot on the roster is **XRPUSD at $1.27** notional (1 lot x $1.2743 at the shipped 1.0x cap); DOGEUSD needs $7.83 — **$0.80 cannot open any position**; seed records amended (Phases.md deviation note, pack §J item 3, draft-pack seed row, `data/active_wallet.json` 0.40 -> 0.80 per operator instruction). **P2.5 live endpoint verified**: production `GET /v2/heartbeat` answers success with live keys (read half; create/ack stays an operator action). **FVG conclusion corrected**: with FVG force-admitted in-process, all 90 FVG-chosen candidates fail at the decision layer (composite p50 52 vs floor 70; 65 NO TRADE / 25 WATCH / 0 GOOD; "not affordable" on 90/90) — **no backtest-admission bug exists**; the earlier changelog line naming one is corrected above.
- **2026-10-18 (late — §J SIGNED, FVG validated+reverted, runbook wired)** — Operator signed §J early: `LIVE_ALLOWED=True` (config/exec_policy.py under lock, bounded override comment), deviation recorded in `docs/Phases.md` under Step D, pack §J marked signed in both pack docs. Four tests that pinned the DEFAULT flag were fixed to pin STATES instead (execution_safety x2, entry_liquidation_guard sandbox resolver, phase_registry agreement check — no assertion weakened); 90 tests green, `test_symbol_params` 15/15, `syntax_verify` 0. **FVG four-step validation: FAIL → reverted** (standing rule, bar not lowered): enabled for XRP SWING, launcher exit 0, but the vectorized backtest admitted **0 FVG trades** (cell unchanged: 37 trades, exp −0.0684, P(exp<=0) 0.5681, OOS 1/3 folds positive, fee share 124.86% of move — still above every bar). Drop-point diagnostic (`data/execution/fvg_drop_point.py`, 619 ticks): the DECISION layer picks FVG as candidate on **90/101** valid ticks — and a second diagnostic with FVG force-admitted in-process settled the mechanism: **all 90 FVG-chosen candidates are invalid at the decision layer** — composite confidence 37-84 (p50 52) vs the 70 floor, graded 65 NO TRADE / 25 WATCH / **0 GOOD**, with "not affordable" co-named on 90/90. **There is no backtest-admission bug** — FVG dies at the same decision-layer wall as every other strategy; the earlier "engine admission gap" reading of this entry was wrong and is corrected here. Config restored to the three-strategy roster; both edits reverted under lock and verified. Runbook wired into pack §J + `tools/preflight_go_live.py` thin alias (verified: exit 1 pre-arming, steps 3-4 PASS live).
- **2026-10-18 (evening — §J walkthrough, go-live runbook, P1.7 probe)** — Built `tools/golive_day_runbook.py` (read-only, ordered: three keys → live-key allowlist → book-flat → kill-switch readiness; dry-run today: steps 1-2 FAIL as designed pre-signature, steps 3-4 PASS — **venue confirms 0 open legs / 0 resting orders right now**, receipt `data/execution/golive_day_runbook_receipt.json`). Built `tools/entry_supply_probe.py` and ran it (exit 0): entry starvation decomposed per strategy (row 1.7b) — the ONE legitimate supply candidate is **FVG enable-for-XRP-SWING** (358 valid/week, confidence 95, post-fee-positive prior). §J walkthrough delivered to the operator: all four signature items have current evidence; §A discrepancy already corrected in the two governance docs — the pack itself needs only an amendment note.
- **2026-10-18 (late — Gate 1.7/1.8 + P2.1)** — P2.1 **venue-proven** (exit bodies carry product_id; rehearsal rested both exits on an open position). Gate 1.8 **reconciled**: DOGE SWING engine sign is positive (+0.0571) on the long window; the old −0.1459 was a 30-day slice — but P 0.2878 still bars the cell (row 1.8 added). Gate 1.7 **quantified**: 94.0% of ticks have no strategy direction; floor 40 would yield 0 ready because the 70 floor-failures are all graded NO TRADE; recommendation = accept low frequency for the micro-pilot (row 1.7 updated). Pasted blocker list reconciled: E-2 already resolved (allowlist OFF), P3.1 written, P2.7/P2.1/P2.6 done, M1 0/4 is Option B (rows 1.1/1.7/1.9).
- **2026-10-18 (P1.2)** — regenerated ALL FOUR cell exports (DOGE SWING/SCALP, XRP SCALP launchers exit 0; XRP SWING earlier today): **M1 gate = 0 of 4 pass** on fresh evidence (table in row 1.2 above). The positive-cell allowlist now refuses every cell; do not lower the bar — this is the honest measurement.
- **2026-10-18 (later)** — P0.2 **fully closed**: operator approved the sheet; 4 phantom rows archived with backup; ambiguous clusters 5 → 3 (all adjudicated keeps). **Entire P0 list closed.** Moving to P1.2 (regenerate cell exports + M1 re-read).
- **2026-10-18** — P0.1 verified clean; P0.2 auto-part closed + decision sheet issued; rehearsal PASS 11/11 (2 defects fixed); preflight unblocked; WS1 criterion met (XRP 4 days); momentum re-validated FAIL; CI gate files tracked; operator pack completed.
