# Maker fees, exit models, and the confidence gate — 2026-10-02

Four questions, four measurements. This is the writeup of what the
data said, including the parts that did not go the way the request
expected.

**Read section 0 first.** Two production bugs were found and fixed
while doing this work; one of them destroyed an entire backtest round.

---

## 0. Two bugs found and fixed (the reason round 7 is gone)

### 0a. My hollow-export guard destroyed round 7

Round 7 (`7 02-10-26 1307 to 1307`, started 13:07:53) lost **all four
legs**. Every launcher exited 1 and wrote no files:

```
13:44:19 BTC swing   exit=1
14:09:58 ETH swing   exit=1
14:09:59 BTC scalp   start
```

```
HollowExportError: export for BTCUSD SWING claims total_trades=41
but the candle window is EMPTY — refusing to write a hollow file
```

**Cause.** Earlier the same day (commit `67dc6c6`, 13:09) I extended
the hollow-export guard with a rule that read `export["candles"]`.
That field is sourced from `run["total_candles"]` — **a key
`BacktestEngine.run()` has never emitted.** So the field was `None`
on every export, historical and new alike. Verified against all eight
shipped ledgers: every one would have been rejected.

The guard was not detecting hollow exports. It was rejecting every
export, and it looked like it was working. A guard that cannot tell
healthy from hollow is worse than no guard, because it is believed.

**Why the tests missed it.** The one fixture that exercised
`save_run_export` had been given a hand-written `total_candles: 1000`
— the very field the real engine omits. The fixture was shaped to
please the assertion instead of to resemble production. That is the
whole lesson, so `tests/test_export_candle_window.py` now builds its
fixture from the engine's real return shape and additionally reads
the shipped ledgers off disk.

**Fix.**
- The candle-window check moved to `save_run_export`, where the
  caller's actual candle list is visible, and treats `None` as
  "not supplied" rather than "empty".
- `BacktestEngine.run()` now emits `total_candles`, so the export's
  `candles` field means something. Every export before today carries
  `candles: null`.
- The `win_rate` half of the rule was sound and is kept.

Round 7 is unrecoverable. It had already produced its most valuable
number — **BTC swing 41 trades** against 13 in the previous round, a
3x jump confirming the round-8.1 pipeline fixes work — but the
evidence was never written, so it cannot be cited.

### 0b. A trailed paper position crashed the app on startup

Unrelated to the fee work, found while running the suite: four test
files failed at **collection**, because `PaperTradingService` is a
module-level singleton and its constructor raises.

```
ValueError: BUY levels must satisfy stop_loss <= entry < take_profit
```

The live book held an open BTCUSD BUY at entry 86,391.50 whose stop
had been trailed to 86,728.81 — **above** entry, correctly locking
+0.3373 of profit. `PaperPosition.__post_init__` demanded
`stop_loss <= entry` for a BUY, so the exact state the engine's own
`trail_stop()` and `move_break_even()` write was unrepresentable.
It persisted fine, then `_recover()` raised on the next restart.

**Fix, in two parts.**
1. The invariant is now the one that actually matters: the stop must
   stay on the reachable side of the target (`BUY stop <
   take_profit`, `SELL stop > take_profit`). A locked-profit stop is
   valid; an unreachable stop is not.
2. `_recover()` quarantines an unrestorable record, names it on
   stderr, and loads the rest of the book. Recovery reads state
   written by a previous build; one bad row must not take down every
   importer.

`tests/test_paper_trailed_stop.py` covers both, including
trail-then-restart end to end.

---

## 1. Maker-entry re-cost of SOL/DOGE scalp (read-only, `tools/maker_recost.py`)

Delta India, GST-inclusive: taker 0.059%, maker 0.0236%. Maker is
**60% cheaper per side**.

The tool re-prices every entry leg of a saved ledger at the maker
rate, leaving the exit at taker (stops and targets are marketable, so
a maker exit is not a real assumption). It validates itself against
the file: recomputed fees match the reported `total_fees` to 4.6e-09,
which is the export's own 8-decimal rounding.

| | SOLUSD SCALP | DOGEUSD SCALP |
|---|---|---|
| trades | 106 | 123 |
| gross pnl | +25.78 | +2.63 |
| fees @ taker | 16.38 | 7.81 |
| fee saving @ full fill | **4.91** (30.0%) | **2.34** (30.0%) |
| net pnl @ taker | +9.41 | −5.18 |
| net pnl @ full maker fill | +14.32 | **−2.84 (still negative)** |
| expectancy/trade | 0.0887 → 0.1351 | −0.0421 → −0.0231 |
| fees as % of move | 63.5% → 44.5% | 297.3% → 208.2% |
| breakeven ENTRY rate | 0.1859% | 0.0397% |
| taker / maker verdict | PASS / PASS | **FAIL / FAIL** |

**Combined: 7.25 saved across 229 trades at full fill; 5.08 at a
realistic p=0.7.**

### The finding that matters: the fee wall unlocks nothing here

A maker entry drops the minimum stop distance from
`2 x TAKER / 0.25 = 0.472%` of price to `2 x MAKER / 0.25 = 0.189%`.
Geometry between those two floors would be *newly tradable* — a
second-order compounding benefit worth more than the fees.

**Zero trades fall in that band on either leg.** The measured stop
distribution starts at 0.474% (SOL) and 0.477% (DOGE) — both sitting
exactly on the taker floor, because `decision/risk/scalp_geometry.py`
already clamps stops up to it. The wall is not rejecting these
trades; it is *defining* them. There is no band left to unlock.

### So the maker lever is smaller than it looked

- **SOL scalp passes either way.** Maker is upside, not a rescue:
  `maker_is_rescue=False`, because the taker rate was already below
  the leg's breakeven entry rate (0.059% < 0.186%).
- **DOGE scalp fails either way.** `maker_is_rescue=True` — it *is*
  fee-limited, the maker rate genuinely helps — and it still cannot
  reach break-even, because its breakeven entry rate (0.0397%) is
  **below the exchange's own maker rate** (0.0236% + the fact that
  fees are charged on both the entry notional and the exit notional,
  while breakeven here is measured against entry notional only).
  No fill rate fixes DOGE scalp. It has no edge.
- The fill-probability sweep moves the verdict **not at all**: SOL
  passes at p=0.0 through p=1.0, DOGE fails at every p.

**Verdict: build the cost model (it is cheap and it removes a real
backtest-vs-live disagreement), but do not expect it to rescue a
losing leg.** DOGE scalp should be judged on its gross pnl of +2.63
across 123 trades — a 32% win rate paying 2.9% of gross in fees is an
edge problem wearing a fee costume.

---

## 2. Per-leg cost model (`backtesting/cost_model.py`)

The engine priced every fill at `fee_rate(symbol, "taker")`. That is
correct for exits and an *unstated assumption* for entries — while
`decision/risk/maker_entry.py` was already deciding REST vs TAKE on
the live path. The backtest and the executor were pricing different
fills for the same decision, which means the backtest could never
falsify the live path.

Three leg types, because a rest that never fills is neither a maker
fill nor a taker fill:

| leg | meaning |
|---|---|
| `taker` | always fills at taker (the historical default) |
| `maker` | always fills at maker (the p=1.0 bound) |
| `rest` | fills as maker with probability `maker_fill_probability`, else TAKES at taker (take-if-crossed — the actual Hummingbot policy) |

**Determinism.** The fill decision is a SHA-256 hash of the trade's
identity (symbol, mode, entry price, entry time), not a shared RNG.
Python's `hash()` is salted per process, so an RNG-based or
hash-based draw would make a sweep non-reproducible on the
verification run. Measured calibration over 5000 trades: p=0.25 →
0.2466, p=0.5 → 0.4986, p=0.7 → 0.6998, p=1.0 → 1.0000.

Sweepable without editing code:
`AEGIS_BACKTEST_ENTRY_LEG`, `AEGIS_MAKER_FILL_PROBABILITY`,
`AEGIS_BACKTEST_EXIT_LEG`.

Every saved export records the assumption (`entry_leg`,
`exit_leg`, `maker_fill_probability`, the three rates, and the
expected blended entry rate), so a reader can always tell how a leg
was priced.

`tests/test_cost_model.py` — **26 tests**, including
`test_taker_taker_is_identical_to_the_old_flat_rate`, which asserts
`rel=0, abs=0.0` agreement with the pre-refactor arithmetic.

---

## 3. Shared exit policy (`decision/exit_policy.py`)

**The bug this fixed:** the backtest engine's `_check_exit` is
BINARY — stop or target, full size, nothing else. The decision engine
computes a trailing stop, a break-even stop and a three-rung partial
ladder on every candle, and `paper_trading/automation.py` applies all
three to live paper positions.

So **every published backtest number described position management
the system does not use**, and nothing in the export said so. You
cannot A/B a trailing stop when the backtest has no trailing stop.

`AEGIS_EXIT_MODEL=binary|managed`, **default `binary`** — nine rounds
of evidence in `docs/ROUND_CHANGES.md` were collected under binary
exits, and an unknown value raises rather than defaulting silently.

`managed` = trail (1.2 ATR) + break-even (+1R) + partial ladder
(30/60/100% of the entry→target distance, matching
`decision/execution/partial_exit.py`), checked stop → partials →
target, with the stop never allowed to loosen.

`tests/test_exit_policy.py` — **22 tests**, including a **differential
test over 20,000 randomised geometries** asserting `binary` is
byte-identical to the original `_check_exit`, including the
"both levels touched → stop first" conservative branch.

Three real bugs the tests caught and I fixed:

1. **Break-even measured R against the *trailed* stop.** Risk shrank
   every candle, so +1R collapsed toward +0 and break-even fired on
   the first favourable tick — silently degrading `managed` into
   "scratch every trade, always". Now measured against the
   *original* entry-to-stop distance, carried through `evaluate`.
2. **Double-close after the ladder completed.** The final rung sums
   to 1.0 and sits on the target, so the next candle reported a
   second full exit. Now tracked with an explicit `remaining` field;
   a position with `remaining == 0` returns `reason_code="closed"`.
3. **Break-even could loosen a stop already in profit.** Once
   trailing pushed a BUY's stop above entry, "move to break-even"
   would *widen* the risk. `managed_stop` now returns `None` unless
   the proposal strictly improves.

---

## 4. The confidence gate — 4 strategies cannot pass their own floor

`tools/confidence_funnel.py` traces every stage between a strategy
evaluating and becoming a candidate, and separately records each
strategy's **raw score**, which the engine discards (invalid rows
carry confidence 0, so a permanently-rejected strategy looks
identical to one that never fires).

Measured on 900-candle slices, stride 9, BTC+ETH × SCALP+SWING:

```
stage                            count (BTC SCALP)
strategy ran                      1209
produced BUY/SELL                  296
passed regime gate                  18
cleared confidence floor            18
LOST AT FLOOR                       0
```

### The floor is not the problem. Signal generation is.

```
strategy                 floor  evals  lost  kept  fired  silent  score range  head >=floor
ADX Pullback                70     93     0     0      0      93             -     0  NEVER FIRES
BB RSI Reversion            62     93     0     0      0      93             -     0  NEVER FIRES
Breakout                    75     93     0     0      0      93             -     0  NEVER FIRES
CHOCH                       70     93     0     1      1      92         70-70      0       1  CANNOT PASS
Donchian Breakout           75     93     0     0      0      93             -     0  NEVER FIRES
Keltner Squeeze             65     93     0     0      0      93             -     0  NEVER FIRES
MACD Momentum                70     93     0     1      1      92         90-90     20       1
RSI Reversion               64     93     0     3      3      90         68-79     15       3
Squeeze Breakout            75     93     0     0      0      93             -     0  NEVER FIRES
VWAP Band Scalp             62     93     0     4      4      90         68-68      6       4
```

- **`LOST AT FLOOR` is 0 in every leg.** Not one candidate in this
  sample was rejected by its confidence threshold. Lowering floors
  would change **nothing** — the obvious "fix" for the 20-trade
  starvation is a no-op.
- **8 of 13 BTC strategies produced zero valid signals.** They are
  blocked by their own entry conditions (`Inside the Donchian
  channel`, `No breakout detected`, `Market not ranging`,
  `Regime TRENDING_BULL not reversion-friendly`), not by config.
- **CHOCH on ETH fires at exactly 70 against a floor of 70** — it
  passes (the gate rejects on `< threshold`, not `<=`), on the single
  possible value. One rounding change in its scoring silences it.

### Donchian's scoring was a cliff, not a gradient

From `strategy/donchian_breakout.py`: base 40, +25 regime-aligned,
+10 ranging, +15 ADX≥20. Every reachable total:

| path | score | vs BTC floor 75 | vs ETH floor 80 |
|---|---|---|---|
| breakout only | 40 | fail | fail |
| breakout + ranging | 50 | fail | fail |
| breakout + ADX | 55 | fail | fail |
| breakout + ranging + ADX | 65 | fail | fail |
| breakout + aligned | 65 | fail | fail |
| breakout + aligned + ADX | **80** | pass (+5) | **pass (0 headroom)** |

So Donchian traded **only** when the regime was aligned AND ADX ≥ 20
simultaneously; every other path topped out 10 points under the
floor. ETH's floor of 80 sat exactly on Donchian's maximum of 80 —
the strategy was structurally incapable of trading there.

**Rescaled** (base 45, aligned +18, ranging +10, ADX≥20 +15,
ADX≥30 +7; ceiling 85) and ETH's floor moved 80 → 75:

| path | before | after | BTC (75) |
|---|---|---|---|
| breakout only | 40 | 45 | fail |
| + ADX≥20 | 55 | 60 | fail |
| + ADX≥30 | — | 67 | fail |
| + ranging + ADX≥20 | 65 | 70 | fail |
| + ranging + ADX≥30 | — | **77** | **pass** |
| + aligned + ADX≥20 | 80 | **78** | **pass** |
| + aligned + ADX≥30 | — | **85** | **pass** |

Qualifying paths: **1 of 6 → 3 of 7**. Headroom: **+5 → +10** on BTC,
**0 → +10** on ETH.
`tests/test_donchian_score_band.py` pins the *shape* (ceiling above
floor, >=5 points of headroom, more than one qualifying path,
strictly ordered by confirmation strength) rather than the numbers,
so a future re-tune cannot silently reintroduce the cliff.

### The rescale did NOT increase trade count — and that is the finding

Re-running `tools/confidence_funnel.py` after the rescale:

```
Donchian Breakout   75  93 evals  0 lost  0 kept  0 fired  93 silent
LOST AT FLOOR = 0 across 1,953 evaluations
```

**Zero change**, exactly as the pre-rescale measurement predicted.
Donchian is silent on 93/93 candles because it is *"Inside the
Donchian channel"* — it never reaches its scoring block. The rescale
fixed a real structural defect, and it moved the number that matters
by zero. Claiming otherwise would be the easy lie.

### What actually blocks the 20-trade minimum

The 20-trade floor is a correct statistical requirement. The cells
cannot reach it because:

1. **Signal starvation** (dominant): 8/13 BTC strategies never fire.
   Entry conditions, not confidence floors.
2. **Regime partitioning**: reversion strategies are explicitly
   blocked in TRENDING_BULL/TRENDING_BEAR (120 + 81 occurrences), and
   each regime partition shrinks every cell's sample further.
3. **Candle budget**: a full 136k-candle leg produced **10 trades
   total** across all strategies on BTC scalp. Reaching 20 trades in
   *one cell* needs a larger archive or a wider roster, not a lower
   floor.

**Lowering the floors would raise trade count by zero.** The honest
levers are signal generation and archive size.

---

## What is wired, and what is proven

Both modules are **wired into the engine** and both default to the
historical behaviour.

`BacktestEngine.__init__` now takes `cost_model=` and `exit_policy=`;
both default to `None`, which resolves from the environment per run
and lands on **taker/taker** and **binary**. Every export now records
the assumption it was made under:

```json
"cost_model":  {"entry_leg": "taker", "exit_leg": "taker",
                "maker_fill_probability": 0.0,
                "expected_entry_rate": 0.00059, ...}
"exit_policy": {"exit_model": "binary", ...}
```

The cost model resolves per TRADE, not per run: the maker/taker
decision is hashed from the trade's identity at entry, carried on the
position as `entry_fill`/`exit_fill`, and reused when the trade closes
— so the entry leg's fee can never disagree with the one booked at
open. `exit_fill` is taker by default because stops and targets are
marketable.

### Proof of no-op

Three independent layers, weakest assumption first:

1. **Unit — exit decision.** `tests/test_exit_policy.py` runs the
   policy against a verbatim copy of the engine's original
   `_check_exit` over **20,000 randomised geometries**, including the
   both-touched-choose-the-stop branch. Zero mismatches.
2. **Unit — fee arithmetic.**
   `tests/test_cost_model.py::test_taker_taker_is_identical_to_the_old_flat_rate`
   asserts `rel=0, abs=0.0` agreement with the pre-refactor
   expression.
3. **End to end.** `tools/exit_cost_model_proof.py` loads the
   pre-refactor engine **from git HEAD** as a second module and runs
   both in one process, on the same candles, through the same
   `BacktestRunner` post-processing, then diffs the entire trade
   ledger — entry, exit, quantity, `entry_fee`, `exit_fee`, pnl,
   `exit_reason`, balance — plus every summary metric.

Layer 3 exists because layers 1–2 cannot catch a wrong argument at
the call site. It refuses to report a pass when the slice produced
zero trades (a 12k-candle ETH scalp slice produced 1 trade — "proves
nothing" — so the meaningful comparison needs a denser leg).

**Result — BTCUSD SWING, 45,000 candles:**

```
trades 12 | net 4.87752607 | fees 1.34383107
IDENTICAL — the refactor is a no-op at the defaults.
(every one of 12 trades matched on entry, exit, quantity,
 entry_fee, exit_fee, pnl and exit_reason)
```

The pre-refactor engine was loaded from git HEAD and run in the same
process against the same candles through the same `BacktestRunner`
post-processing. Zero differences across the whole ledger.

### The export guard fix, verified in production

The reclaimed round's BTC swing leg (`exit=0`, previously
impossible) wrote a valid export:

```json
{"symbol": "BTCUSD", "mode": "SWING", "candles": 136250,
 "summary": {"total_trades": 41, "win_rate": 39.02,
             "profit_factor": 1.2124, "net_pnl": 4.70240883},
 "cost_model":  {"entry_leg": "taker", "exit_leg": "taker",
                 "maker_fill_probability": 0.0,
                 "expected_entry_rate": 0.00059},
 "exit_policy": {"exit_model": "binary"}}
```

`candles: 136250` is the field that did not exist before — it is why
the broken guard fired. BTC swing at **n=41, WR 39.0%, PF 1.21** is
the first leg in three rounds to clear the 20-trade verdict minimum;
round 8's TP 2.5R variant printed PF 1.10 on n=18, which is why the
2.0R revert was correct.

### Test count

| file | tests |
|---|---|
| `tests/test_cost_model.py` | 26 |
| `tests/test_exit_policy.py` | 22 |
| `tests/test_export_candle_window.py` | 9 |
| `tests/test_paper_trailed_stop.py` | 13 |
| `tests/test_donchian_score_band.py` | 13 |

Full sweep (excluding the 6 network/API-key files) is green.

### Not done

- **Full eight-leg byte-comparison.** A complete 8 x 136k-candle
  re-export is ~4 hours. The slice proof above covers the engine
  logic; what it does not cover is the export-file bytes, which
  additionally differ *by construction* because they now carry the
  `cost_model`/`exit_policy` blocks.
- **The in-flight round has a MIXED code baseline and must be
  discarded.** Its legs launch as separate processes, and the edits
  landed mid-round: BTC swing started 15:02:01 (export fix in, wiring
  and Donchian rescale not yet in), ETH swing started 15:38 (all
  changes in). Leg-to-leg comparison within it is invalid. A clean
  round on final code is required before any verdict is written.
- **The 20-trade starvation is not fixed**, because it was never a
  confidence-floor problem. See section 4.
