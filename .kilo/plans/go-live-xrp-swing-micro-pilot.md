# Go-live plan: XRP SWING micro-pilot

## Decisions (resolved)

| Decision | Value |
|---|---|
| Capital | Stay at ~$2.80 effective; only XRP can size to 1 lot |
| Symbols live | XRPUSD|SWING Order Block only (frozen cell) |
| DOGE/ETH | Paper-only until capital + evidence repair |
| Frequency target | Accept ~0.81/day initially (1.5/day is a repair item) |
| Execution path | Unattended live autopilot (operator amendment 5b, 2026-10-29) |
| Prerequisites | Arm and go live now; kill-switch drill after first order |
| Risk caps | Daily loss 5%, 3-consecutive-loss halt, max_open_positions=1 |

## Why only XRP

At $2.80, position sizing (`risk/risk_engine.py`, `decision/risk/position_size.py`) binds before leverage:

- XRP SWING: stop ~0.57%, risk 0.50% → risk budget funds 1 lot only on the tight-stop subset
- DOGE SWING: needs $9.08 deposit for 1 lot at registered risk → 0 lots at $2.80
- ETH SWING: needs $52.93 deposit for 1 lot at registered risk → 0 lots at $2.80

Leverage (100x cap, already set) raises the margin ceiling, not the risk floor. Depositing more into DOGE/ETH would make them *executable*, not *profitable* — both holdouts MISS (DOGE: 29.3% WR, −$0.36, fee share 261%; ETH: 15.8% WR, −$4.04, fee share 23%).

Only XRP SWING has passing OOS evidence: 53.1% WR, +6.43% net, 6.1% fee share, P(exp≤0)=0.0047, DD 1.8%.

## Phase 0 — Arm the live layer (before first order)

1. Add `AEGIS_EXEC_ARMED=1` to `.env` (alongside existing `LIVE_ALLOWED=True`, `AEGIS_EXEC_ENV=live`, `AEGIS_LIVE_CONFIRM=I_UNDERSTAND`)
2. Add in-process `execution_safety_service.arm()` call to app startup so the three-key gate closes
3. Confirm Delta IP whitelist is OFF (rotating residential/CGNAT IP — whitelisting cannot be maintained; `docs/CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md` step 4 requires OFF)
4. Verify `LIVE_ALLOWED` reads True and `requested_env()` returns "live"

## Phase 1 — Go live: XRP SWING via autopilot

1. Enable autopilot in-process: `live_autopilot_service.set_enabled(True)` — off again on restart by design (no persisted enable artifact)
2. Autopilot consumes `execution_ready` payloads from the three frozen cells; only XRP SWING passes scope (`execution/live_scope.py:FROZEN_SWING_CELLS`)
3. Autopilot enforces: scope check, tick-grid snap, stop<entry<target, session stop rules (daily loss 5%, 3-consecutive-loss halt), risk-based lot sizing
4. Every order stamped `via: live_autopilot` in `data/execution/audit.jsonl` and the trade journal
5. One position at a time per symbol; XRP is the only symbol that can open

## Phase 2 — Post-live repair (run in parallel)

1. **Kill-switch mid-flight drill** — run the owed PASS (`docs/GO_LIVE_2026_10_31.md` item 7)
2. **Frequency repair** — XRP SWING at 0.81/day needs to reach 1.5/day; diagnose the `conf<70+not_valid+no_trigger_stamp+no_side` rejections (77% of scans never form a candidate)
3. **DOGE/ETH evidence repair** — both SWING holdouts MISS; run Phase H repair rounds before any live consideration
4. **Capital decision** — if operator wants DOGE/ETH live, deposit ≥$9.08 (DOGE) and ≥$52.93 (ETH) and re-verify sizing

## Phase 3 — Step-8 paper sample (deferred, user accepted going live without it)

XRP SWING paper sample is 0/30. Accrue forward evidence alongside live trading; the paper loop must run for step 8 to accrue.

## Validation

- [ ] `.env` contains `AEGIS_EXEC_ARMED=1`
- [ ] App startup calls `arm()` and `is_armed()` returns True
- [ ] `live_autopilot_service.set_enabled(True)` returns ENABLED
- [ ] First live XRP SWING order appears in `data/execution/audit.jsonl` with `via: live_autopilot`
- [ ] Kill-switch drill PASS after first order
- [ ] Daily journal review each evening; session halts on 3 consecutive losses or 5% daily drawdown

## Open questions

- Initial funding goal target (what balance constitutes "complete"?): not specified — define before scaling beyond micro-pilot
- DOGE/ETH: operator has not confirmed whether to deposit additional capital for them