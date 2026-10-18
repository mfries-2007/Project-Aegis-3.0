# Real-money farming: ranked blockers and what to dispatch next — 2026-10-18

Ranked by "does this alone stop a real order", then by "can this session actually move it".

## 1. IP allowlist on the Delta API key (operator + venue) — fatal, not local
- **Current symptom:** `tools/demo_autopilot.py --preflight-only` reports
  `authenticated_api FAIL` with
  `ip_not_whitelisted_for_api_key` for `154.84.214.29`.
- **Why it matters now:** even the **demo/testnet** autopilot cannot arm, so the
  flight path (demo loop, testnet rehearsal, live verification) is grounded.
- **What to dispatch:** add the current host public IP to the relevant Delta API
  key allowlist, then re-run the preflight until `authenticated_api` is OK.
- **Owner:** operator. **Not a code change.**

## 2. Three-key live gate is intact and still closed (correct, by design)
- Keys: `LIVE_ALLOWED=True` + `AEGIS_LIVE_CONFIRM=I_UNDERSTAND` +
  (`AEGIS_EXEC_ARMED=1` + in-process `arm()`).
- None present; `LIVE_ALLOWED=False` is the correct state.
- The earlier "operator config file" wording was resolved 2026-10-16: the
  implemented key set is the design, and a durable *enable* file was deliberately
  not built.
- **Owner:** operator at Go/No-Go. **No code action this session.**

## 3. Zero `execution_ready` on the allowed XRP/DOGE cell (code-verified blocker)
- Re-measured this session on XRPUSD SWING at $999 balance:
  **0 ready / 138 ticks / 0 separate days**; 99.3% `no_valid_candidate`.
- Funding the wallet to $999 does **not** clear the order path; it clears only
  the `Small account balance` refusal, not the strategy/setup cluster.
- This is the binding technical blocker for any live date.
- **Owner:** WS1 throughput work + verifiable measurement across separate days.
  **Not solvable by tuning a floor.**

## 4. Operator pack + Go/No-Go not done (governance, not engineering)
- P3.1 operator pack (seed, allowlist, caps, stop rules): not written.
- P3.2 Go/No-Go review/signature: scheduled 2026-10-26, not done.
- P3.3 drill/caps audited by code; operator signature remains.
- **Owner:** operator. **No code action this session.**

## 5. Momentum-loss path on the live nozzle (open evidence decision)
- The live path would route through the current momentum confidence surface; that
  surface has not been re-verified as productive on current exports before real
  money uses it.
- **Owner:** re-validate current momentum export(s) and decide whether the first
  live route should be a different cell/strategy until momentum is re-proven.
  **Evidence decision, not a defect.**

## What is already OK and should not be retraced
- Duplicate-row cause fixed; forward path sound (`storage/trade_logger.py`).
- 3-loss stop now counts real trades; daily cap persists across restarts.
- Kill-switch mechanism + both drill halves done 2026-10-16 (venue half found and
  fixed two defects); file currently absent by hand.
- Stale testnet legs flattened and verified 2026-10-16 (note: a 24/7 demo loop
  means "book flat" is not a stable state — stop the loops for a go-live flatten).
- Bracket leg `product_id`, single liquidation predicate, cell-export bar, ledger
  dedupe, and feed-flap guard all built/tested/green per the project's verified
  remaining-work note.

## Recommended dispatch order
1. Allowlist the host IP → re-run preflight → unblock demo loop and rehearsal.
2. With the loop armed, measure `execution_ready` on the currently allowed
   XRP/DOGE cells across separate days and record the funnel.
3. Re-validate the current momentum export(s); decide the first live route
   accordingly.
4. Complete the operator pack and schedule/sign the Go/No-Go on the date the plan
   already names, using the allowlist state and the throughput measurement as
   explicit inputs.

## Honest date
Earliest honest first real-money session per the project's own plan:
**2026-10-27**, after a passed Go/No-Go on **2026-10-26**. At current measured
behavior that date is **not achievable on evidence**; it is only reachable as an
operator-approved, hard-capped micro-pilot under the project's Option B path.

## Companion artifact
`docs/REAL_MONEY_FARMING_OBSTRUCTION_LEDGER_2026_10_18.md` — full ledger with
evidence pointers, the exact preflight failure, the diagnosis result, and the
full recommended next-actions list.
