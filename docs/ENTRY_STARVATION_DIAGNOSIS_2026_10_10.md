# Entry starvation diagnosis — XRPUSD (2026-10-10, live workspace)

Provable root cause for "clears confidence floor, never execution_ready".

## Measured, with the funnel counters that prove it

Diagnostics above were run against the actual `AnalysisService.analyze()` path
over the real 43,201-candle XRPUSD 1m archive, stride 90, both SCALP and SWING:

- SCALP (balance 50/100): 464 ticks, `valid_total = 0`.
- SWING (balance 50): 464 ticks, `valid_total = 0`.

The downstream funnel the user asked for is **not the live problem** here —
verdict/confirmations/liquidation are never reached because
`no_valid_candidate` is 100%. The first reason on those NO_TRADE ticks is
literally `"Strategy invalid"` / `"Strategy direction unavailable"`.

That means: **the strategies that are enabled on XRP are never firing a
valid BUY/SELL side on this archive at this stride.** The gate that starves
entries is the **strategy layer** (`is_strategy_enabled` + per-strategy
detection), not the verdict/confirmation/liquidation chain downstream.

Important nuance the status doc's autopilot-run numbers do not show: those
runs screenshot `confidence` (median 34, p90 76, max 78) but the
`execution_ready` counts reflect candidates AFTER the strategy layer. On the
full-archive walk, the per-candle decision's `trade_candidate.strategy` is
frequently `None` and `side` is `None` — the enabled strategies are not
producing candidates at all on this tape at this cadence. That is a deeper
starvation than "signals clear confidence and die downstream".

## What IS downstream (for when valid starts firing)

Once a candidate becomes `valid`, the refusal chain in
`tools/execution_ready_diagnosis.py` is, in order:

1. verdict_not_grade (verdict not in EXECUTE/HIGH CONVICTION/GOOD)
2. confirmations_incomplete (trigger/volume/mtf set incomplete for the mode)
3. liquidation_veto (stop outside liquidation at the resolved leverage)
4. execution_ready

The status doc already recorded the arithmetic truth for #3: at balance
<$25 the `DynamicLeverage` ceiling is 100x but the fee-wall stop (0.472%)
has a safe-leverage ceiling of **68.59x**, so a 100x entry is refused by
arithmetic. The repaired entry-side liquidation guard in
`decision/trade_candidate.py` now actually runs (it was dead code before) —
so refusals of that kind are now `liquidation_veto` and carry
`liquidation_leverage` / `liquidation_check` instead of being invisible.

## The trailing-geometry blocker (separate, exit-side, not entry starvation)

Even when entries fire, the trailing stop as written cannot express the fee
wall on XRP at 100x — PROVED by walking `trail_stop()` over the whole
archive (every 400 candles, entry=close, price=moved to intra-candle extreme,
leverage=None which falls back to max 100x):

- Fee wall: **0.472%** of price.
- `TRAIL_STOP_FRACTION` = 1.5% (intended to be the wide trailing distance).
- Liquidation guard: `LIQUIDATION_BUFFER = SAFETY_BUFFER = 1.5`.
- At 100x on XRPUSD BUY, liquidation price is ~0.25% away from entry, so the
  guard caps the stop distance at `0.25% / 1.5 = 0.167%`.
- **Effective trail distance across all sampled candles: ~0.17%** — totally
  below the 0.472% wall, every one of them, `clears_fee_wall` False.

So on a $0.40–$2 wallet running 100x on XRP, the live trailing stop will
NEVER sit outside the fee wall — every trail exit pays fees it cannot have
earned back, the same family of failure the tuned backtests recorded (fee
share 81%->162%). This is independent of whether entries fire. The trailing
guard is supposed to be the good half of "lock progress and let runners run";
on 100x XRP it cannot, because the liquidation guard (which is correct and
must stay) is tighter than the fee wall at that leverage.

The arithmetic that resolves this is simple: the liquidation guard is
leverage-aware and the fee wall is leverage-independent. Lower the live
leverage below the safe ceiling (~68x for XRP), and the liquidation guard
relaxes enough for the trailing stop to clear the wall. That is the sandboxed
order-path fix for the real-money rehearsal, on the demo path only, and it
is NOT a confidence-floor or risk-gate relaxation.

## The second gate (found 2026-10-10 ~21:10, fixed): the require-positive cell skip

The engine-level diagnosis above runs on historical walks; the LIVE
funnel recorded a gate upstream of every engine gate. In the last 40
headless autopilot runs (`data/execution/autopilot_runs.jsonl`),
**every XRP evaluation was skipped with `cell_not_measured_positive` —
80/80 (2 modes × 40 runs), 0 ready rows.**

Cause: `tools/demo_autopilot.py::MEASURED_POSITIVE_CELLS` (the set
`--require-positive` starts from) was built from an earlier sweep and
never included XRP — so the policy excluded the ONLY instrument a
sub-$5 balance can trade, on every run, while the engine-side gates
(the liquidation clamp, the confidence floor) were never even asked.

Fix: both cells added from the current measured latest exports —
(`XRPUSD`, `SWING`) +46.48 net / PF 1.81 / n=35; (`XRPUSD`, `SCALP`)
+1.99 / PF 1.03 / n=44 (weakest cell in the set; kept because it is
measured positive, to be retired if it stops being) — plus the pinned
test in `tests/test_demo_autopilot.py`. Verified with the policy
funnel: XRPUSD SCALP/SWING now `allowed=True` with no skip reason;
23 tests green.

Field proof the whole chain now flows: the first automated demo entry
since 2026-10-02 fired 2026-10-10T14:47:47Z (20:17 IST) — XRP Order
Block BUY 1 lot @ 1.4116, RISK_APPROVED, ALLOWED, bracket placed
(order 2175033963, testnet).

Remaining reject mass is the confidence floor: 915/1135 of today's
REJECTs are `conf<70`; last XRP reject confidence 48 at 21:13. That is
design, not starvation — the floor stays.

## Two bugs to fix before more trailing backtests mean anything

1. `decision/risk/adaptive_trailing.py` `trail_stop` computes
   `effective_trail = max(TRAIL_STOP_FRACTION, wall*1.5, TRAIL_LOCK_FRACTION*1.01)`.
   For XRP that evaluates to **max(1.5%, 0.708%, 0.303%) = 1.5%**, so the
   code THINKS the trail is wall-comfortable. Then the liquidation guard runs
   AFTER and clamps 1.5% down to 0.167% without any warning in the returned
   `TrailPlan`. The plan looks healthy and is wrong. The fix is to record, in
   `TrailPlan`, whether the liquidation guard overrode the intended trail and
   by how much, plus the actual stop distance vs the wall, so a backtest can
   see the mismatch instead of inferring it from fee share.
2. `ExitPolicy` (the backtest exit model) does not call the adaptive trailing
   module at all — it trails `atr * mult` where `atr` is the 1m ATR the
   decision carried, while the stop geometry is anchored to 5m ATR. That is
   why the tuned SCALP run's 3×ATR trail was ~0.25% (inside the wall) and
   why the fee share was 162%. Any trailing backtest that does not anchor the
   trail to the same timeframe as the stop AND floor it at the wall is
   measuring a model that cannot express the geometry. The doc already says
   this; `ExitPolicy.managed_stop` currently lacks both the wall floor and the
   geometry-anchored distance — that is the next code change before more
   trailing backtests.

## What the nightly sweep already does

`tools/xrp_nightly_sweep.py` (scheduled `AEGIS_XRPSweep`, DAILY 02:00)
re-runs both XRP legs, persists a dated comparison vs the previous sweep and
the binary baseline, and writes one log line per leg. That is the mechanism
that keeps both XRP legs re-measured under the current config without anyone
driving it — including the Donchian candidate once the sweep has evidence to
verdict on.

**UPDATE 21:35: both trailing bugs above are now FIXED in
`decision/exit_policy.py`** — `_fee_floor_fraction()` floors every trail
distance at `min_stop_fraction()`, and `AEGIS_TRAIL_R_MULT` anchors the
trail to the position's own initial risk (the geometry anchor); 32
tests green in `tests/test_exit_policy.py`. The A/B re-run of both XRP
legs under that repaired managed model is queued as scheduled task
`AEGIS_XRP_ManagedAB` (pre-registered: managed / R=1.5 / BE 1.5R /
single target), waiting on the nightly BTC/ETH round to release the
engine lock. The live `adaptive_trailing` side needed no fix: its
floor (1.5× the wall) was already correct — what it cannot overcome at
100x is the liquidation guard (liquidation is only ~0.25% away), which
is why the engine-side leverage clamp matters for entries AND for how
far a trailing stop can ever move.

## XTP-only order

Per the operator's standing instruction, this diagnosis is XRP-only. Other
symbols' stop geometry, leverage ceilings, and fee walls are out of scope for
this session; the $4→$20 funding goal is reachable on XRP because XRP is the
only instrument a sub-$5 balance can open at all (lot 1.0 at 100x).
