# Real-money farming — executive summary, 2026-10-18

## What you asked
Check for **all** remaining obstructions before going real-money live for fund
farming, and overcome them as soon as possible.

## What I found
The request resolves into three fatal blockers plus one open evidence decision,
and none of the fatal ones were removable this session — because the first one is
a venue allowlist problem that grounds the whole flight path, and the second is a
measured zero-throughput result that capital alone does not fix.

## The one thing that is actively grounding the system right now
`tools/demo_autopilot.py --preflight-only` fails the authenticated-api check with
`ip_not_whitelisted_for_api_key` for `154.84.214.29`. Public API is fine;
signed calls are rejected. So even the **demo/testnet** autopilot cannot arm
right now. That blocks the demo loop, the testnet rehearsal, and any live
verification until the host IP is on the relevant Delta API key allowlist.

## The binding technical blocker, measured
Even at an artificial $999 balance, the currently allowed XRP/DOGE cell does not
reach the order path on the sampled window:
- `tools/execution_ready_diagnosis.py`, XRPUSD SWING, 7000 candles, stride 50,
  $999 balance
- **0 execution_ready / 138 ticks / 0 separate days**
- 99.3% `no_valid_candidate`, 121 `NO TRADE`, 17 `WATCH`

Funding the wallet clears only one top refusal (`Small account balance`) and none
of the strategy/setup cluster. So "fund and go" is not a complete remedy for the
throughput blocker.

## The governance blockers, as written in the project's own docs
- Three-key live gate intact and still closed (`LIVE_ALLOWED` OFF,
  `AEGIS_LIVE_CONFIRM` unset, `AEGIS_EXEC_ARMED` unset) — correct by design.
- Operator pack not written.
- Go/No-Go review/signature not done (scheduled 2026-10-26 per
  `docs/GO_LIVE_2026_10_31.md`).
- Kill-switch drill and caps are wired/tested; operator signature remains.

## The open evidence decision
The live path's momentum confidence surface has not been re-verified as
productive on current exports before routing real money through it. That is an
evidence decision, not a code defect.

## What is already done and should not be retraced
- Duplicate-row cause fixed; forward path sound.
- 3-loss stop counts real trades; daily cap persists across restarts.
- Kill-switch mechanism + both drill halves done 2026-10-16 (venue half found and
  fixed two defects); file currently absent by hand.
- Stale testnet legs flattened/verified 2026-10-16.
- Bracket leg `product_id`, single liquidation predicate, cell-export bar,
  ledger dedupe, feed-flap guard all built/tested/green per the project's
  verified remaining-work note.

## Earliest honest first real-money session (per the project's own plan)
**2026-10-27**, after a passed Go/No-Go on **2026-10-26**. At current measured
behavior that date is **not achievable on evidence**; it is only reachable as an
operator-approved, hard-capped micro-pilot under the project's Option B path, and
only after the allowlist, throughput measurement, and operator pack are in place.

## What would actually move this timeline
1. You allowlist the current host public IP on the relevant Delta API key, then
   re-run `python -X utf8 -m tools.demo_autopilot --preflight-only` until
   `authenticated_api` is OK.
2. With the loop armed, I measure `execution_ready` on the currently allowed
   XRP/DOGE cells across separate days and record the funnel.
3. I re-validate the current momentum export(s) and we decide the first live route
   from that evidence.
4. We complete the operator pack and do the Go/No-Go on the date the plan already
   names, using the allowlist state and the throughput measurement as explicit
   inputs.

## New artifacts
- `docs/REAL_MONEY_FARMING_OBSTRUCTION_LEDGER_2026_10_18.md`
- `docs/LIVE_MONEY_FARMING_BLOCKERS_2026_10_18.md`
- `docs/REAL_MONEY_READINESS_FARMING_DISPATCH_2026_10_18.md`
- `docs/REAL_MONEY_FARMING_EXECUTIVE_SUMMARY_2026_10_18.md`

## One line
The system is correctly blocked from live money today; the first move that
unblocks the flight path is the IP allowlist, and the first move that would make
"fund and go" a real remedy is a verified `execution_ready` signal across separate
days — not more capital.
