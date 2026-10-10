# XRP real-money status — 2026-10-10 (00:xx UTC)

Written for a real-money goal: earn principal on XRP (app funding target
$20; operator's first milestone $4 by end of Saturday 10-10). Active
wallet approved to trade: **$0.40** (`data/active_wallet.json`).

Everything below is measured or verified, not planned. Where something
could not be verified it says so.

---

## 1. THE BLOCKER — no automated entry is possible right now

> **RESOLVED IN PART, 2026-10-10 ~21:35 — numbers below kept as the
> original measurement.** Two gates were starving entries, both fixed:
> (a) the entry-side liquidation veto refused every 100x candidate
> (ceiling for the 0.472% stop is 68.59x) — the engine now clamps
> resolved leverage to `safe_leverage_for_stop()` and counts
> `leverage_clamped_to_ceiling` in the funnel; (b) the headless
> autopilot's `--require-positive` gate skipped **both XRP cells** on
> **80/80 of the last 80 XRP evaluations** (`cell_not_measured_positive`)
> because `MEASURED_POSITIVE_CELLS` predates the XRP exports — both
> cells are now in the set (measured: SWING +46.48/PF 1.81/n=35, SCALP
> +1.99/PF 1.03/n=44) and the pinned test updated. **Field proof: the
> first automated entry since 10-02 fired 2026-10-10T14:47:47Z (20:17
> IST)** — XRP Order Block BUY @1.4116, risk-approved, bracket placed
> (order 2175033963). What still refuses most ticks is the confidence
> floor (915/1135 of today's REJECTs are `conf<70`; last XRP reject
> confidence 48) — which is the floor doing its job and stays put.

This is the headline. Strategy tuning cannot earn anything until entry
fires, and today it does not.

Evidence:

* Execution layer **is armed** — last `ARMED` event 2026-10-09T16:55:53Z,
  reason "scheduled autostart" (`data/execution/audit.jsonl`).
* Last **automated** demo ENTRY: **2026-10-02** (`data/execution/demo_trades.jsonl`).
  Everything since is `origin: MANUAL`.
* Recorded autopilot runs (`data/execution/autopilot_runs.jsonl`, 26 runs,
  2026-10-04 02:41–06:21 UTC — the only funnel data on disk):
  * XRPUSD confidence: median 34, p90 76, max 78.
  * XRP runs with confidence **≥70: 6**. With **≥75: 5**.
  * XRP runs that were **execution_ready: 0**.
  * All symbols/modes, same file: max confidence 86, p99 78 — plenty of
    runs clear the 70/75 floors, and none became ready.

So the refusal is **not** the market being quiet and **not** the
confidence floors alone: the gate chain (valid gate / verdict /
confirmations / fee wall) is refusing signals that clear their
confidence floor. This is the same class of starvation already diagnosed
once in `docs/VALID_GATE_DIAGNOSIS_2026_10_02.md`.

**Next action (read-only, no money risk):**

```bash
python -X utf8 -m tools.valid_gate_diagnosis --symbol XRPUSD
```

and read the funnel counters (`decision_engine.FUNNEL`: which gate
consumed each candidate). Do **not** lower a floor to force trades
before that diagnosis — forcing the gate is how unaffected churn gets in.

---

## 2. Risk arithmetic for $0.40 → $4 (be clear-eyed)

* XRP is the only instrument a sub-$5 balance can open (lot 1.0, 100x).
* At max size on a $0.40 wallet, a 0.472% stop-out costs ≈ **46% of the
  wallet**. Two in a row ≈ −71%.
* Sub-$10 balances are sized 5–10% risk per trade by the risk tier, so
  normal sizing risks 5–10%, not 46%.
* $0.40 → $4 is **+900%**. With the measured SCALP edge (+0.27R gross,
  fees 0.24R at the wall) that is not reachable by grinding; it needs a
  few leveraged winners. That is a **gamble ratio, not a plan** — the
  guardrails below exist so the gamble cannot end the account.

---

## 3. Measured evidence (51,360 XRPUSD 1m candles, ~35 days)

| ATR14 (% of price) | p25 | median | p75 |
|---|---|---|---|
| 1m | 0.055% | 0.082% | 0.123% |
| 5m | 0.161% | 0.224% | 0.322% |
| 15m | 0.308% | 0.428% | 0.598% |

Fee wall (taker): **0.472%** of price; maker-entry expected floor 0.3304%.
A 2.2×ATR stop clears the wall: 1m **5.7%** of the time, 5m **53.2%**,
15m **91.9%**. This is why SCALP is fee-fragile and SWING is healthy,
and why no 1m-scale geometry can pay taker fees.

### 30d / 1m backtests (balance book 100, risk 2%/trade — percentages scale, dollars do not)

| Leg | trades | WR | net | PF | fee share | max DD |
|---|---|---|---|---|---|---|
| SCALP binary | 66 | 31.8% | +6.41 | 1.05 | **81.2%** | 47.7 |
| SCALP managed *defaults* | 119 | 22.7% | **−41.45** | 0.28 | **429%** | 41.4 |
| SWING binary | 27 | 51.9% | +42.46 | **2.13** | **16.0%** | 13.1 |

Per strategy (net, same window):
SCALP Momentum **−8.73** (39 trades) vs SCALP Order Block **+15.14** (27);
SWING Momentum +14.58 (16) vs SWING Order Block +27.88 (11).

Interpretation:
* The managed-exit **defaults** (trail 1.2×ATR, BE 1R, 30/60/100 ladder)
  are destructive on a 5m-anchored scalp stop — 1.2 ATR is less than half
  the 2.2-ATR stop, so winners are cut early and the ladder doubles trade
  count and fees. That is a *parameter* result, not a verdict on trailing.
* The venue path rides **static brackets** (binary), which is the
  measured-best exit model for SWING. Do not enable venue-side trailing
  without an A/B that beats binary.
* Widening SCALP stops is **not** supported by the data: the wall-adjacent
  bucket was the best performer (avg +0.38R) and 0.8–1.2% stops bled
  (−0.20R). The fix was removing the negative-expectancy strategy, not
  widening geometry.

### Tuned SCALP run — still negative, and it isolates WHY

41 trades (Order Block only; Momentum disabled as intended),
WR 17.1%, net **−22.12**, PF 0.23, fee share **162%**, walk-forward
**0/3 folds positive**.

The exit parameters here were already wide (trail 3.0×ATR, break-even
1.5R, single target), so the failure is not "the trail was too tight"
in the naive sense. It is the **timeframe anchor**: `ExitPolicy` trails
off the ATR the decision carried — the **1m** ATR14 (median 0.082%) —
while the stop geometry is anchored to the **5m** ATR (0.224%). A 3×1m-ATR
trail is ~0.25% of price, i.e. *inside* the 0.472% fee wall, so every
trail exit pays fees it cannot have earned back. It also explains the
trade count RISING (41 vs 27 binary Order Block): faster exits re-arm
entries, and turnover is what fee share measures.

The live module does **not** have this fault: `adaptive_trailing` floors
the trail width at 1.5× the fee wall (≈0.708% for XRP). The lesson to
carry forward: any backtest of trailing must anchor the trail to the
same timeframe as the stop geometry AND floor it at the wall;
`ExitPolicy` currently does neither.

---

## 4. Changes shipped and verified (2026-10-09/10)

* `decision/risk/adaptive_trailing.py` (new) — tick-accurate,
  balance- and liquidation-aware trailing stop **and** trailing TP;
  multi-symbol by construction. Guards: never worsen; trail width
  ≥1.5× the wall; stop-out capped at 50% of balance on the actual
  position; stop kept 1.5× inside liquidation.
* `decision/execution/trailing_stop.py` — delegates to the above when a
  symbol is known. **Fixes a live bug**: the old path rounded trailing
  stops to 2 decimals (up to a cent on XRP — the same order as the fee
  wall and the whole scalp stop). Legacy arithmetic preserved for
  symbol-less callers.
* `decision/decision_engine.py` — trailing call now passes symbol /
  balance / quantity, uses the open position's entry, and publishes
  `trailing_take_profit`.
* `paper_trading/engine.py` + `paper_trading/automation.py` — new
  `trail_target()` and `_improves_target()` apply the trailing TP on the
  **paper** path (extends the target only, never tightens it).
* `decision/automation_payload.py` — carries `trailing_take_profit`
  (whitelist guard).
* `decision/exit_policy.py` — managed parameters now env-addressable:
  `AEGIS_TRAIL_ATR_MULT`, `AEGIS_BREAKEVEN_AT_R`,
  `AEGIS_PARTIAL_FRACTIONS`. Unset = bit-identical defaults.
* `config/strategy_config.py` — XRP Momentum **mode-disabled on SCALP**
  (measured net −8.73, overlapping winner/loser confidence), stays on
  SWING (+14.58).
* `tests/test_adaptive_trailing.py` (new, 12 tests);
  `tests/test_symbol_params.py` stale fallback test fixed.

Verified: `core.syntax_verify` clean (327 sources); `core.source_lock
verify` clean; all suites above green with exit status captured.

Not verified / not done:
* The wallet/venue path applies **no trailing** (`demo_trading_service`
  returns "managing" and rides the static bracket); that is a deliberate
  deferral pending an A/B, not an oversight.
* No live demo tick has exercised the new trailing code end-to-end.
* Tuned SCALP run finished: net −22.12, PF 0.23, fee share 162%,
  walk-forward 0/3 folds positive (see section 3 — the trail/timeframe
  anchoring fault). Export: `data/backtests/XRPUSD_SCALP_latest.json`.
* Tuned SWING leg not run. XRP Donchian candidate not built (needs its
  own measured run before it may join the roster).
* `ExitPolicy.managed_stop` still lacks a fee-wall floor and a
  timeframe-anchored trail; that is the next code change before any
  further trailing backtest is meaningful.

---

## 5. Enablement checklist for a real-money session

1. `AEGIS_EXEC_ARMED=1` must be in the app's environment (it is, per the
   10-09 arm events) and the layer must be armed from the toolbar.
2. Confirm the demo/live mode the app is running and the active wallet
   (`data/active_wallet.json` = 0.40).
3. Run the gate diagnosis (section 1) **before** touching any floor.
4. Keep `MAX_TRADES_PER_SESSION` and the kill switch armed
   (`execution_safety_service.is_engaged()`).
5. First trades: watch `data/execution/demo_trades.jsonl` and
   `data/execution/demo_latency.jsonl`; the bracket SL/TP is the exit
   until venue trailing is A/B'd.
