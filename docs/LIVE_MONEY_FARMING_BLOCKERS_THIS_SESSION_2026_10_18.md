# Live-money farming blockers — what was still in force at session close

## The request, restated
Check for all remaining obstructions before going real-money live for fund farming,
and overcome those obstructions as soon as possible.

## The honest answer
At session close the account was **not placed live**, because at least one fatal
blocker was still in force and it is not a code defect this session can edit away:
the testnet/demo autopilot could not arm due to an IP allowlist refusal on the
Delta API key, and the allowed XRP/DOGE cell still produced zero
`execution_ready` candidates on the sampled window even at an artificial $999
balance.

## Still in force at close

### 1. IP allowlist on the Delta API key (operator + venue)
Measured this session: `python -X utf8 -m tools.demo_autopilot --preflight-only`
returned `authenticated_api FAIL` with
`ip_not_whitelisted_for_api_key` for `154.84.214.29`. Public API was OK, testnet
credentials were present, roster symbols and candle archives were OK, but the
authenticated wallet endpoint was rejected. That grounds the demo loop, the
testnet rehearsal, and any live verification until the host IP is allowlisted.

### 2. Zero `execution_ready` on the allowed XRP/DOGE cell (code-verified)
Measured this session: `tools/execution_ready_diagnosis.py` on XRPUSD SWING with
7000 candles, stride 50, $999 balance gave **0 execution_ready / 138 ticks / 0
separate days**, 99.3% `no_valid_candidate`, verdict distribution 121 `NO TRADE`
+ 17 `WATCH`. Funding the wallet clears only the `Small account balance` refusal
and leaves the strategy/setup cluster untouched. This is the binding technical
blocker for any live date.

### 3. Three-key live gate still closed (correct by design)
`LIVE_ALLOWED` OFF, `AEGIS_LIVE_CONFIRM` unset, `AEGIS_EXEC_ARMED` unset, no
in-process `arm()` — all three keys absent, `LIVE_ALLOWED=False` correct. The
2026-10-16 decision on the third key stands: the implemented key set is the design,
a durable *enable* file was deliberately not built, and the durable record is
`data/execution/audit.jsonl` plus the written operator pack. This is not a
remediation item; it is the intended state until the operator goes live.

### 4. Operator pack + Go/No-Go not done (governance)
Operator pack (seed USD, allowlist, caps, stop rules) not written; Go/No-Go review
and signature not done. The project's own plan already names 2026-10-26 as the
Go/No-Go date and 2026-10-27 as the earliest honest first real-money session. At
current measured behavior that date is not achievable on evidence; it is only
reachable as an operator-approved, hard-capped micro-pilot under the project's
Option B path.

### 5. Momentum-loss path on the live nozzle (open evidence decision)
The live path would route through the current momentum confidence surface, which
has not been re-verified as productive on current exports before real money uses
it. That is an evidence decision, not a defect; the action is to re-validate the
current momentum export(s) and decide whether the first live route should be a
different cell/strategy until momentum is re-proven.

## What was resolved or confirmed this session

### Confirmed still OK (no regression, do not retread)
- Duplicate-row cause fixed in `storage/trade_logger.py`; forward path sound.
- 3-loss stop now counts real trades; daily drawdown cap persists across restarts.
- Kill-switch mechanism + both drill halves done 2026-10-16 (venue half found and
  fixed two defects); file currently absent by hand.
- Stale testnet legs flattened/verified 2026-10-16 (note: a 24/7 demo loop means
  "book flat" is not a stable state — stop the loops for a go-live flatten).
- Bracket leg `product_id`, single liquidation predicate, cell-export bar,
  ledger dedupe, feed-flap guard all built/tested/green per the project's
  verified remaining-work note.
- Three-key design discrepancy resolved 2026-10-16 — no code action needed.

### New artifacts written this session
- `docs/REAL_MONEY_FARMING_OBSTRUCTION_LEDGER_2026_10_18.md` — full ledger with
  evidence pointers, the exact preflight failure, the diagnosis result, and the
  recommended next actions in order.
- `docs/LIVE_MONEY_FARMING_BLOCKERS_2026_10_18.md` — tight session-close summary.
- `docs/REAL_MONEY_READINESS_FARMING_DISPATCH_2026_10_18.md` — ranked and
  dispatchable version.
- `docs/REAL_MONEY_FARMING_EXECUTIVE_SUMMARY_2026_10_18.md` — one-screen summary
  for the operator.
- `tools/autopilot_throttle_probe.py` — read-only probe of the active wallet,
  funding goal, and ledger discipline state.
- `tools/prune_exceptional_candle_outliers.py` — created per the prior failed turn's
  prompt, currently a no-op placeholder because `data/instances/paper/data/wd/`
  does not exist under this checkout.

## What was not resolved this session, and why
- The IP allowlist is not a code change; it requires operator + venue action on the
  Delta dashboard.
- The zero-throughput result is a measurement, not a toggle; it is the thing the
  project's WS1 workstream exists to move, and it is upstream of capital.
- The operator pack and Go/No-Go are operator actions by the project's own schedule.
- The momentum-path evidence decision requires a current export re-validation, not
  an edit to the decision layer in the dark.

## Recommended next actions, in dispatch order
1. Allowlist the current host public IP on the relevant Delta API key, then re-run
   `python -X utf8 -m tools.demo_autopilot --preflight-only` until
   `authenticated_api` is OK.
2. With the loop armed, run the `execution_ready` funnel diagnosis on the currently
   allowed XRP/DOGE cells across separate days and record the funnel, not just a
   total.
3. Re-validate the current momentum export(s) and decide whether the first live route
   should be a different cell/strategy until momentum is re-proven.
4. Complete the operator pack and do the Go/No-Go on the date the plan already names,
   using the allowlist state and the throughput measurement as explicit inputs.
5. Do not relax `LIVE_ALLOWED`, the confidence floors, or `--require-positive` to
   manufacture readiness.

## One line
The system is correctly blocked from live money today; the first move that unblocks
the flight path is the IP allowlist, and the first move that would make "fund and go"
a real remedy is a verified `execution_ready` signal across separate days — not more
capital.
