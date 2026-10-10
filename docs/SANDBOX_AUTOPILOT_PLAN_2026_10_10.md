# Sandbox autopilot + real-money XRP readiness — plan & progress

**Owner:** this session. **Mode:** end-to-end wiring, sandbox (testnet demo) only.
**Real-money standing rule:** no live order path without operator's explicit
ultimate permission. Nothing here lowers a confidence floor or relaxes a risk
gate to force trades. Sandbox work must never touch the live-money code path.

## Ground truth (measured, not assumed)

- **The sandbox autopilot IS already wired.** `analysis_service.analyze()`
  (line ~673) calls `demo_trading_service.tick(decision_for_automation)` on
  every non-backtest tick. The "wiring" the goal asks for is really:
  (a) prove the tick→order path works end to end, (b) diagnose why
  `execution_ready` never fires, (c) fix the root cause on the **sandbox
  order path / rehearsal sizing only**, not by loosening strategy gates.

## The gate chain a tick must survive to reach a demo order

1. Strategy produces a valid side (BUY/SELL).  ← `valid_gate_diagnosis` shows
   **86.2% strategy_no_setup + 9.8% regime_gate** = 96% die here; only 4% fire.
2. `candidate.valid` = True (confidence floor 70/75 per strategy, etc.).
3. `verdict` ∈ {EXECUTE, HIGH CONVICTION, GOOD} — needs conf/edge/quality AND
   `execution_confirmed` (trigger + volume/mtf, mode-aware).
4. Confirmations: SCALP = trigger & (vol|mtf); SWING = trigger & vol & mtf.
5. Liquidation veto (`trade_candidate.py` ~384): stop must sit inside liq with
   `SAFETY_BUFFER=1.5`. At $0.40 wallet → DynamicLeverage=100x but fee-wall
   stop 0.472% has a **68.59x ceiling** → 100x entries are REFUSED by arithmetic.
6. `execution_ready` = valid AND verdict-grade AND not liquidation-vetoed.
7. demo_trading_service.tick: enabled+armed+kill-switch off, session cap
   (5/day), single tracked symbol, has levels → `place_market_order` on testnet.

## Documented blocker (status doc + current_task.md, 2026-10-10)

p90 confidence 76 / max 78 in 26 runs, yet **execution_ready = 0** always. So
signals clear the confidence floor and die **downstream** — verdict tier,
confirmations, or the (now-live) liquidation veto. That is the real target.

## Execution order (safe, reversible, each step verified)

- [ ] **Phase 1 — Diagnose downstream.** Build `tools/funnel_diagnosis.py`:
      drive real `AnalysisService.analyze()` (non-backtest) over stored XRP
      candles/many bars, count how many candidates pass `valid` but then die at
      verdict-grade / confirmations / liquidation-veto. Print which gate
      consumed the 0 execution_ready. READ-ONLY (never places an order).
- [ ] **Phase 2 — Confirm the arithmetic blocker** (leverage 100x vs 68.59x
      ceiling) is the dominant kill for the sub-$25 wallet, from live counters.
- [ ] **Phase 3 — Fix on the sandbox order path only.** The remedy is a
      leverage at/below the liquidation ceiling on the *rehearsal/demo* path
      (and/or a documented demo-safe leverage clamp) — NOT lowering the
      strategy confidence floor. Confirm `liquidation_veto` stops firing for a
      leveraged-but-ceiling-safe leverage on the demo manager.
- [ ] **Phase 4 — Prove end to end.** Point demo manager at a stubbed/injected
      client OR run the real testnet path in dry-run; show one execution_ready
      decision flowing through `demo_trading_service.tick` to an order result
      (or a captured stub result) with the guardrails intact.
- [ ] **Phase 5 — Verify.** `python -m core.syntax_verify`, the new tool runs,
      and any new/edited tests pass. Update status doc with measured result.

## Guardrails (do not violate)

- One file, one agent: take `core.source_lock.edit_lock` before editing shared
  sources; re-read before edit.
- Never `git add -A`; stage only own paths. Do not commit/push unless asked.
- No live-money order path. No confidence-floor relaxation. No risk-gate
  loosening to manufacture trades.
