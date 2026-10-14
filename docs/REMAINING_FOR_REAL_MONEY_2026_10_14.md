# Remaining work for real-money automated trading (XRP + DOGE)

**Compiled:** 2026-10-14, by the implementation agent.
**Sources:** `docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` (Gates 0-5),
`docs/REAL_MONEY_READINESS_CHECKLIST.md` (P0-P3), `docs/BASELINE_STATUS_2026_10_13.md`
(Gate 0 freeze), and live code/state measured this session.

**Standing rule (unchanged):** `LIVE_ALLOWED` stays `False`. No real order, no arming,
no relaxed threshold. This list is work, not authorization.

---

## TL;DR — the honest gate to real money

The safety/execution layer is in good shape. What blocks automated real-money
trading is **not** safety code — it is (1) the **evidence** (no cell is proven
trustworthy yet), and (2) a short list of **engineering + operator** items. The
single hardest blocker is **execution_ready throughput = 0**: the system, over a
100-tick XRP SWING walk, produced candidates but never one that reached
`execution_ready` (100% `no_valid_candidate`, ~85% `strategy_no_setup`). Without a
cell that actually fires, there is nothing to rehearse or fund.

---

## A. DONE this session (do not redo)

| Item | Where | Proof |
|---|---|---|
| Per-trade margin capped at 25% of balance | `decision/risk/position_size.py` | `tests/test_decision.py` (2 tests) |
| Notional ceiling (1x balance) stops sizing blowup | `decision/risk/account_projection.py` | `tests/test_account_projection_sizing.py` (7 tests) |
| Three-key live activation impossible with any one missing | `tests/test_execution_safety.py` | combinatorial negative test |
| Gate 0 baseline bundle + measured readiness sheet | `docs/BASELINE_STATUS_2026_10_13.md`, `data/backtests/baseline_2026_10_13/` | hash-stamped archive |
| `config/exec_policy.py` tracked (fresh-checkout fix) | commit `eadb7b3` | reachability guard green |

All committed locally (`eadb7b3`, **not pushed**). 119 safety tests + 50
persistence/autopilot tests green.

## B. Safety & execution — remaining (mostly operator / other agents)

- **0.5 Kill-switch drill** — fire GUI `Ctrl+Alt+K` AND the file path on testnet;
  confirm open orders cancel and new entries stop. **Operator action.**
- **0.6 Flatten stale testnet legs** — reduce-only close; assert 0 open. **Operator action.**
- **0.2 Phantom/unit-mismatched ledger rows** — 5 historical clusters, all
  `opened_at IS NULL`, pre-2026-10-07. **Surfaced by `tools/reconcile_trades_db.py`**
  (handles the `opened_at IS NULL` ambiguous clusters for review) --
  but that file is being actively built by another agent; the
  adjudication itself is **operator action, not code**.
- **2.1 Bracket-leg `product_id`** — **DONE (this session, `f93e3ca`).** Bracket legs now clear
  tick precision and are guarded against invert/cross (a leg that rounds
  to the wrong side of entry is refused) in `execution/order_manager.py`.
  Live bracket schema still needs the testnet rehearsal to confirm.
- **2.2 Liquidation ceiling** — one predicate for `safe_leverage_for_stop()` +
  `check_entry()` so they cannot disagree by ULP. **Another agent is implementing
  `liquidation_slack()` now — do not collide (`decision/risk/liquidation.py`).**
- **2.5 Deadman endpoint** — **wiring DONE (this session, `1264e7e`):** the deadman
  now starts on `arm()` and stops on `disarm()` in `ExecutionSafety`
  (fail-closed if it cannot start). **Live endpoint still unverified** —
  confirm it in the testnet rehearsal, or document the exchange-side gap.
- **2.6 Prod product-ID fetch + latency probe** — **DONE (this session, `4f6c8d0`).** `tools/prod_product_probe.py`
  fetches the public prod /v2/products read-only (no creds), compares each
  roster id + spec vs config, and reports latency. **Live result: all 6
  ids+specs match, ~1.4 s.** Fails soft (exit 2) if the endpoint is unreachable.
- **2.7 Full testnet rehearsal on final config** — place → bracket on open → manage →
  cancel/flatten → restart/reconcile, plus the P0 negative tests. **Harness EXISTS
  (`tools/rehearse_testnet.py`, unfillable orders, testnet-pinned);
  RUNNING it needs demo keys + arming = operator action. Not yet run.**
- **2.8 Round-results → ledger reconciliation** — every session's closed trades must
  reconcile to store + exchange. **In progress -- another agent
  owns `tools/reconcile_trades_db.py` (contested ` M`); not mine to
  duplicate.** Operator/other-agent track.

## C. Evidence & throughput — remaining (research agent, the real blocker)

- **1.1 execution_ready throughput = 0** (the critical path). Need ≥1 cell producing
  `execution_ready` on ≥3 separate days.
- **1.7 XRP SWING entry frequency** — three strategies find no setup on this tape.
  Either accept a low-frequency cell, or add a strategy with its own walk-forward.
- **1.4 Learning rows 91/200** — need 200+ before the scorecard means anything.
- **1.6 Evidence cells at bar (n≥50) = 0/40** — 40 before any scale-up.
- **1.5 Trainer ship gate** — OOS AUC 0.426 < 0.55. Keep the gate; do not ship the
  model; the gates must stand without it.
- **DOGE SWING sign instability** — corpus walk-forward positive, engine negative
  (−8.17 on 2026-10-11). Reconcile; if the sign flips across comparable runs, block DOGE.
- **DOGE SCALP / XRP SCALP fee gates** — DOGE SCALP 44.7% and XRP SCALP 134.6% fee
  share, both above the cost gate. Keep out of the live allowlist until actual-fee
  economics pass.
- **1.3 `_cell_export_positive()` looser than stated bar** — it ignores `P(exp ≤ 0)`.
  Adopt `P(exp ≤ 0) ≤ 0.20` in the gate itself. **Small, safe code fix in
  `tools/demo_autopilot.py` — currently owned by another agent (`M`).**

## D. Operator-only (Gate 5) — cannot be done by an agent

- **3.1 Operator pack in writing** — seed USD, allowlist, caps, stop rules, uptime plan.
- **3.2 Go/No-Go review + signature** — approve live (or a documented micro-pilot
  exception), automation vs manual-confirm, seed amount. Scheduled 2026-10-26.
- Choose **strict path** (80% OOS WR mandatory) vs **documented early micro-pilot
  exception** (one symbol, one lot, manual confirm, one position, smallest seed).

## E. External blockers (no code)

- **Rotate the Delta key pair + purge `f06c438` from git history** — secret is in
  pushed history. Runbook: `docs/CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md`.
- **`api.india.delta.exchange` DNS failure + demo-key IP whitelist** — per
  `docs/REMAINING_WORK` B-1, IP whitelisting must be **OFF** at Delta.

---

## The one-line rule for anyone picking this up

Safety code is largely in hand. The path to real money runs through **making one
cell actually fire and prove itself out-of-sample** (C), closing the **bracket /
deadman / rehearsal** engineering items (B), and an **operator decision** (D).
Do not relax a threshold to manufacture readiness. `LIVE_ALLOWED` stays `False`.
