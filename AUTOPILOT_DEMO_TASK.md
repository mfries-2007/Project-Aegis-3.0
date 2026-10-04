# Training Phase — Demo Autopilot (root task file)

**Created:** 2026-10-03
**Owner:** operator task
**Status:** Phase 1 blocked on one decision (see §2). Phases 2-4 unblocked.

---

## 1. The goals as given

| # | Goal | Status |
|---|---|---|
| 1 | Add 2 more symbols (actively traded / growing) and wire them fully into the system | ready to build |
| 2 | Complete autopilot for the Delta **demo** account across all symbols | blocked on §2 |
| 3 | Record every trade — strategy, mode, entry reason, exit reason — to an Excel sheet under `data/` | ready to build |
| 4 | Starting balance **$99**; make money from it | see §2 — the target as written is not reachable |
| 5 | Use proper strategy, not random entries | already enforced by the engine |
| 6 | Take as many trades as possible | **conflicts with #4** — see §2 |

---

## 2. The conflict, stated with the project's own numbers

Goals 4 and 6 pull in opposite directions. Every backtest export on disk
(`data/backtests/*_latest.json`, 662 trades):

| Cell | Trades | Net | Per trade |
|---|---|---|---|
| ETHUSD_SWING | 18 | +4.06 | **+0.225** |
| SOLUSD_SCALP | 106 | +9.41 | **+0.089** |
| BTCUSD_SWING | 42 | +2.62 | +0.062 |
| DOGEUSD_SWING | 73 | +3.00 | +0.041 |
| DOGEUSD_SCALP | 123 | −5.18 | −0.042 |
| SOLUSD_SWING | 71 | −3.56 | −0.050 |
| BTCUSD_SCALP | 172 | −9.63 | −0.056 |
| ETHUSD_SCALP | 57 | −1.11 | −0.019 |
| **TOTAL** | **662** | **−0.39** | **−0.001** |

**The measured edge across everything is zero to three decimal places.**

Two consequences, both arithmetic rather than opinion:

1. **$99 → $200 (+$101) by 8 Oct is not reachable by trading.** At the best
   measured cell that is 448 trades in 5 days (~90/day) on a single
   symbol — and that cell is `ETHUSD_SWING`, n=18, which is not a sample
   anyone should trade on. On the aggregate edge it would take ~170,000
   losing trades.

2. **"Take as many trades as possible" makes the balance worse, not
   better.** A round trip on $99 costs **$0.117** in fees. At an edge of
   −0.001/trade, more trades is a faster bleed. Volume is not the missing
   ingredient; volume is the *opposite* of it.

This is a demo account, so nothing here is at risk and I will build all of
it. What I will not do is loosen the strategy gates to manufacture trade
count, or resize positions to hit a number — that converts a measurable
project into an unmeasurable one, and the resulting spreadsheet would look
like evidence while proving nothing.

**The decision needed (§9 below) is how the autopilot should behave, given
the edge is currently zero.**

---

## 3. What already exists (do not rebuild)

| Asset | Location | Note |
|---|---|---|
| Autopilot service | `app/services/demo_trading_service.py` (638 lines) | enable/disable, `tick()`, maker tick, exit ladder, ladder reconcile, recorder polling, latency verdict |
| Maker trial | `decision/maker_trial.py` | 30-filled-rest gate, verdict suppressed until earned |
| Maker dashboard | `tools/maker_dashboard.py` | fill rate / adverse selection / fee drag, `--watch` |
| Fee wall | `decision/risk/fee_wall.py` | leg-aware, maker floor 0.3304%, off by default |
| Collection mode | `decision/collection_mode.py` | `AEGIS_COLLECTION_MODE=1`, 3.8× trade uplift |
| Research capture | `decision/research_hook.py` + `backtesting/research_recorder.py` | candidates captured before gates, `refused_by` tagged |
| Instruments | `config/instruments.py` | BTCUSD, ETHUSD, SOLUSD, DOGEUSD registered |

**Excel capability confirmed:** `openpyxl` and `pandas` both import
successfully in `.venv`. No new dependency needed.

**Not available:** `xlsxwriter` (not installed, not required).

---

## 4. Phase 1 — two new symbols

Add 2 symbols beyond BTC/ETH/SOL/DOGE, chosen on Delta activity/growth.

Wiring checklist per symbol — every item is required, a partial symbol
silently no-ops at runtime:

- [ ] `config/instruments.py` — `InstrumentSpec`: `symbol`, `lot_size`,
      `tick_size`, contract multiplier. **Lot size is not cosmetic**: DOGE
      is 100 coins/lot, BTC is 0.001. A wrong lot size mis-sizes every
      position.
- [ ] `config/instruments.py` — fee tier confirmation (all four current
      symbols share one tier; verify the new ones do too, or the fee wall
      silently uses the wrong rate).
- [ ] `strategy/registry.py` — `SYMBOL_STRATEGY_CLASSES` entry.
- [ ] `strategy/<sym>/` package — roster + per-symbol tuning, or an
      explicit fallback to the shared classes.
- [ ] Candle archive seeded for 1m/5m/15m (`data/candles/<SYM>/`), or
      every ATR-based gate returns `None` and the symbol never trades.
- [ ] `decision/risk/market_risk.py` / geometry tests pass for the new
      contract size.
- [ ] A backtest export for the new symbol, so the new symbol is measured
      before it is traded rather than after.

---

## 5. Phase 2 — autopilot completion

Depends on §9. Mechanical work that is ready regardless of that answer:

- [ ] Per-symbol enable/disable so autopilot can run all 6 symbols or a
      chosen subset.
- [ ] **Enforce the measured-positive roster by default.** 4 of 8 cells
      are net-negative; autopilot should not be trading them.
- [ ] Position sizing from the $99 balance with a hard per-trade and
      per-day loss cap.
- [ ] Exposure cap across simultaneous positions — on $99, three open
      positions can each be sized as if it had the whole account.
- [ ] Kill switch: stop after N consecutive losses or a daily drawdown
      limit, and write the reason.
- [ ] Reconciliation against exchange state on restart.

---

## 6. Phase 3 — the Excel recorder

Output: `data/trades/trade_log.xlsx` (plus a CSV twin for diffing).

One row per trade, one sheet per concern:

**Sheet `Trades`** — timestamp, symbol, mode, side, strategy, quantity,
entry price, stop, target, exit price, exit timestamp, R achieved, gross
P&L, fees, net P&L, collection-mode flag, exit reason.

**Sheet `Entries`** — one row per entry decision: candidate time, symbol,
mode, strategy, confidence, regime, structural SL/TP, stop fraction, TP
fraction, fee-wall verdict, maker verdict, entry reason string.

**Sheet `Exits`** — one row per exit: trigger (target / stop / ladder rung
/ time / manual / risk kill), the price that caused it, the rule that fired.

**Sheet `Summary`** — per symbol×mode: trades, win rate, expectancy,
profit factor, net, and fees paid. Fees shown as their own column because
they have been the dominant cost term in every round so far.

---

## 7. Phase 4 — measurement loop

- [ ] Excel export driven from the recorded events, not hand-assembled.
- [ ] Per-cell expectancy recomputed nightly so "is this symbol still
      profitable" is answered by data, not by memory.
- [ ] Symbols that turn negative get retired from the autopilot roster
      automatically rather than waiting for someone to notice.

---

## 8. Acceptance criteria

1. Two new symbols trade on demo with correct sizing (verified against the
   exchange's contract spec, not assumed).
2. Autopilot runs unattended across the chosen roster and survives a
   restart without duplicating a position.
3. Every trade, entry reason and exit reason appears in the workbook.
   Spot-check 10 trades against the event log; all 10 must reconcile.
4. No position can be sized beyond the balance, and the loss cap is
   enforced in code, not by convention.
5. The full gating sweep stays at its known baseline: `EXIT=1` with only
   `test_side_divergence_gate.py::TestStoredLegs::test_no_stored_leg_diverges_sharply`.

---

## 9. DECISION NEEDED — how should autopilot behave given a ~zero edge?

This is the one thing I will not decide unilaterally, because the two
answers produce opposite systems and neither is safer by default.

**Option A — profitable-cells-only.** Autopilot trades only cells with
measured positive expectancy (SOLUSD_SCALP, ETHUSD_SWING, BTCUSD_SWING,
DOGEUSD_SWING). Fewest trades. This is the only configuration that can
plausibly make money, and it will not make $200 by 8 Oct.

**Option B — collection mode.** Autopilot runs `AEGIS_COLLECTION_MODE=1`
and maximises trade count purely to build training data, accepting that the
balance will drift down. This serves the stated motto ("collect trade data
so we can train our AI") and treats the balance as a cost of the dataset.
It does not make $200 either, and it makes the account *smaller*.

**Option C — both, tracked separately.** Run A on the balance and B on a
second account or a shadow ledger, so the trading data accrues at volume
while the $99 is only risked on the profitable cells.

My recommendation is **C**, because it separates the two goals that are
currently fighting: the dataset and the P&L. But this is your call and
your money — it is not a decision I should make silently and then report
as progress.
---

## 10. Progress log

### Done

**Phase 1 — symbols wired (complete).** Delta's public product endpoint
(`GET /v2/products`, `contract_type=perpetual_futures`, `state=live`)
returns **exactly six live perpetuals**. Your four, plus two:

| Symbol | contract_value (lot) | tick_size | exchange taker (pre-GST) |
|---|---|---|---|
| **XRPUSD** | 1.0 | 0.0001 | 0.0300% |
| **PAXGUSD** | 0.001 | 0.01 | 0.0200% |

Both are registered in `config/instruments.py` with the values read from
the API — **not guessed**. Lot size is not cosmetic: DOGE is 100 coins per
lot, BTC is 0.001, so a wrong value mis-sizes every position by that ratio
silently. Both fall through `strategy/registry.py` to the shared 12-class
roster and resolve to **10 enabled strategies** in both SCALP and SWING.

Note PAXG is **gold-backed**, not crypto. Different volatility profile,
different session, different regime behaviour — it needs its own measured
cell before it is trusted, and it should not be assumed to behave like the
altcoins.

**Phase 3 — Excel recorder built (complete).**
`python -X utf8 -m tools.trade_excel_export` writes
`data/trades/trade_log.xlsx` from the three trade stores plus the
collection journal. Sheets: `Trades`, `Entries`, `Exits`, `Summary`.
First run: **51 trades, 11 open entries**. Missing fields are written
empty, never zero — a zero claims a cost was measured; an empty cell says
the store does not record it.

---

## 11. TWO BLOCKERS — resolve before any autopilot runs

### BLOCKER A — recorded trades do not match a $99 account

From `data/trades/completed_trades.jsonl`:

```json
{"symbol": "DOGEUSD", "quantity": 169200.0, "leverage": 15.0,
 "entry": 0.09216, "pnl": -218.42, "fees": 18.52}
```

Notional = 169,200 × 0.09216 = **$15,590**, at 15x leverage ⇒ ~**$1,039
of margin**. The Excel Summary inherits this: DOGEUSD shows both `-212.15`
and `+3283.05` net, which cannot happen on $99.

`decision/risk/position_size.py` correctly caps notional at
`balance x leverage`, so this is not a sizing bug — it means **the balance
those trades were sized against was roughly $1,039, not $99.** Either the
demo balance is not what was stated, or those rows are from an earlier
larger-balance run and are still being read as if they were current.

**Resolve before autopilot:** confirm the live demo balance, and decide
whether legacy rows are excluded from the P&L sheet or tagged as
historical. An Excel sheet that mixes a $99 account with $1,039 positions
is worse than no sheet, because it looks authoritative.

### BLOCKER B — the fee assumption may be 5x too high

`config/instruments.py` assumes one tier for every symbol: taker 0.05%,
maker 0.02% (0.059% / 0.0236% with GST). The exchange reports:

| Symbol | exchange taker | code assumes | ratio |
|---|---|---|---|
| BTCUSD, ETHUSD | 0.0100% | 0.0590% | **5.0x** |
| SOLUSD, DOGEUSD, XRPUSD | 0.0300% | 0.0590% | 2.0x |
| PAXGUSD | 0.0200% | 0.0590% | 3.0x |

**This is the single highest-value open question in the project**, because
the fee wall is the binding constraint on everything:

- A $99 round trip currently costs **$0.1168**; at BTC/ETH's real rate it
  would be **$0.0234**.
- The stop floor of 0.472% would fall to roughly **0.094%** — which would
  admit a large band of currently-refused trades, and could move the
  measured edge off zero.

**Do not act on this yet.** The endpoint's `taker_commission_rate` may be
a base tier rather than this account's tier, and the demo/testnet schedule
may differ again. But it must be verified against the account's own fee
schedule before the fee wall is trusted to be calibrated — and if the real
rate is 5x lower, a large part of the "the edge is zero" finding above is
an artefact of assuming the wrong fee.

---

## 12. Phase 2 BUILT — and both blockers RESOLVED (2026-10-04)

I could resolve both blockers myself from the API rather than waiting,
and **one of my earlier findings was wrong.**

### BLOCKER A — RESOLVED. Balance is $107.06, account is flat.

Read live from the testnet wallet (`/v2/wallet/balances`, authenticated):

| | |
|---|---|
| USD available | **107.0554** |
| Open positions, all six symbols | **0** |

So the account is real, reachable, and flat. It is **$107.06, not $99** —
which reconciles the ~$1,039 notional in the historical DOGE row as a
row from an earlier, larger-balance era rather than a sizing bug.

**But the contamination is still real**, and now I know its exact
extent. `data/trades/completed_trades.jsonl` holds **33 rows**: 31 with
`strategy: null` and 2 labelled `SMOKE_TEST`. Notionals run from **$25.39
(median) to $41,636 (max)**. These are fixtures and smoke-test rows, not
a trading history, and they are mixed into the same store the live
system reads.

### BLOCKER B — RESOLVED, and the code was RIGHT all along.

Read from the **testnet** product endpoint (the earlier "5x too high"
figure came from the *production* endpoint, which is a different venue):

| Symbol | testnet taker | code assumes | verdict |
|---|---|---|---|
| BTCUSD, ETHUSD, SOLUSD, DOGEUSD, XRPUSD | 0.0005 (0.05%) | 0.0005 | **correct** |
| PAXGUSD | 0.0001 (0.01%) | 0.0005 | 5x overstated, minor |

`config/constants.py` assumes taker 0.05% pre-GST, which is exactly
what testnet charges. **The fee wall's 0.472% stop floor is correctly
calibrated for the environment the autopilot trades in.** My earlier
warning that the fee assumption might be 5x too high was based on the
wrong venue and does not apply here.

### The contamination is worse than "legacy rows", and it is live

`learning/realised_fee_tier.py` measures realised fees **from that same
contaminated journal** and currently reports:

```
taker ratio 22.89x the modelled rate   (realised 0.0135 vs modelled 0.00059)
148 fills, $433.99 total notional
```

`config/instruments.py` already warns about this at import. It is a
**fixture artefact, not a real fee**: 148 fills for $434 of notional is
$2.93 per fill, which is smoke-test sizing. The account is being
charged nothing like 22x. **Do not trust any measured fee tier until the
journal is separated from fixtures** — a 22x reading would make the fee
wall either impossible to satisfy or wildly over-restrictive.

### Phase 2 built: `tools/demo_autopilot.py`

One command, full roster, unattended. It drives the **same**
`AnalysisService` the GUI drives — no parallel decision path.

| Mode | Places orders? | Purpose |
|---|---|---|
| `shadow` (default) | **no** | decisions recorded; data accrues for the model |
| `demo` | yes (testnet) | real virtual-fund orders, behind ARM + ack |
| `collection` | no | shadow with economic gates stood down (~3.8x trade set) |

**Preflight is the part that matters.** It refuses to arm demo mode
unless the *authenticated* endpoint answers. This is not ceremony: during
this work the wallet call intermittently returned
`ip_not_whitelisted_for_api_key` while **public reads stayed perfectly
green**. A runner that only checked the public API would have reported
"running" and placed nothing at all. A test asserts exactly that
failure mode, and I verified the test fails when the auth check is
removed.

Caps enforced in code, not by operator discipline: `--max-trades`,
`--max-consecutive-losses` (default 3), `--daily-drawdown-limit`
(default 10%, sticky once tripped), and `--require-positive` which
trades only the four measured-positive cells.

```
python -m tools.demo_autopilot --preflight-only
python -m tools.demo_autopilot --mode shadow --cycles 1
python -m tools.demo_autopilot --mode demo --require-positive \
    --max-trades 5 --i-have-checked-the-roster
```

**Verified:** preflight 7/7 pass; a shadow cycle analyses all 12
symbol x mode pairs with **0 errors**; both new symbols produce real
candidates (XRP conf 34, PAXG conf 48). Log:
`data/execution/autopilot_runs.jsonl`.

## 13. Symbol wiring — the missing link, now closed

Registering a symbol in `config/instruments.py` was **not sufficient**.
`symbol_service.available()` returns `config.constants.DEFAULT_SYMBOLS`,
which feeds the autopilot rotation. XRPUSD and PAXGUSD were registered
but absent from that list, so **the scanner would never have visited
them and they would have silently never traded.** Fixed, plus:

- `tools/backfill_candles.py` now imports `DEFAULT_SYMBOLS` instead of
  restating it — a second literal is a second place to forget a symbol.
- Candle archives seeded for both new symbols, 30 days at 1m/5m/15m
  (XRP 43,203/8,642/2,882; PAXG 43,201/8,642/2,882). Without these
  every ATR gate returns `None` and the symbol cannot trade at all.
- All six symbols resolve to 12-13 strategy classes.

## 14. Still open

- **Journal contamination.** 31 unlabelled + 2 SMOKE_TEST rows in the
  store the learning pipeline reads. This is what makes the 22.89x fee
  reading and the impossible Excel Summary figures. It is the one thing
  still between this and a trustworthy dataset.
- **Collection mode produced 0 ready decisions** in the smoke run.
  Confidences were 34-51 against 70-75 floors, and the economic gates
  are not the binding constraint — the per-strategy confidence floors
  are. Widening the fee wall cannot fix that.
- **$200 by 8 Oct remains not claimed.** Balance $107.06; measured edge
  across 662 trades is −0.001/trade.

## 15. GATE REGRESSION — not mine, and it blocks autopilot paper mode

The full gating sweep went from its known baseline (`EXIT=1`, **1**
failure) to **46 failures**. I traced every one.

**Single root cause, in another thread's in-flight edit:**

```
paper_trading/engine.py:129
    if self._fee_capture_open:
AttributeError: 'PaperTradingEngine' object has no attribute '_fee_capture_open'
```

`open_position()` (line 129) and `close_position()` (line 591) both read
`self._fee_capture_open` / `self._fee_capture_close`, but
`PaperTradingEngine.__init__` (line 85) **never accepts or assigns
them**. A repo-wide search finds no other writer — the read sites were
added without the constructor wiring that feeds them.

**Proof it is not my change:** I stashed my two source edits
(`config/constants.py`, `tools/backfill_candles.py`) and re-ran the
affected files. **Identical 45 failures.** My change is not implicated.

**I did not fix it.** `paper_trading/engine.py` is another thread's
modified file, the fix requires a constructor signature change that
only the author knows the intent of, and inventing a default could
silently change paper-trading fee accounting. Reported, not touched.

**What it does block:** the paper-trading path raises on every position
open, so the autopilot's shadow/collection modes cannot currently
record paper trades — only the engine decisions, which do work (0
errors across all 12 pairs). Demo mode routes through
`demo_trading_service`, not this engine, so it is unaffected.

## 16. Excel Summary now marks contaminated cells

`tools/trade_excel_export.py` gained a `suspect_notional` column. A
trade whose notional exceeds **$500** could not have come from the $107
account, so any cell containing one is marked with its count:

| cell | net | marker |
|---|---|---|
| BTCUSD SWING | −249.04 | 1/11 over $500 notional |
| DOGEUSD SWING | −212.15 | 1/2 over $500 notional |
| **DOGEUSD unknown** | **+3283.05** | **6/6 over $500 notional** |

That last row is the impossible +3283 on a $107 account, and it is now
self-evidently untrustworthy rather than quietly presented as a result.
The threshold is a size, not a list of known-bad rows, so it stays
correct as new fixtures arrive and as the balance changes.

Tests: `test_trade_excel_export.py` (16), `test_demo_autopilot.py` (23).
Full gate over my own files: **218 passed, EXIT=0**.

## 17. All four limitations addressed (2026-10-04)

### 17a. The engine regression — REPAIRED (46 failures -> 0)

`PaperTradingEngine.__init__` now accepts and assigns
`fee_capture_open` / `fee_capture_close`. The defaults are **None, not
a writer**: the engine may not import `execution/` (Phase 12), so a
directly-constructed engine (tests, replay, backtest) must not append
to the live fee journal.

Both call sites now also pass `leg="entry"` / `leg="exit"`. Without it
the two rows both carried `role="taker"`, the journal grouped them into
one leg, and the exit fee rate would have been averaged into the entry
one.

### 17b. The 22.89x fee reading — TWO real bugs, not just litter

**Bug 1, a 1000x unit error.** The engine reports size in BASE UNITS;
`realised_fees.fill_notional_usd()` computes
`price x size x lot_size` because venue fills report size in
CONTRACTS. For BTC (lot 0.001) that divides notional by 1000 and
inflates the measured rate exactly 1000x. Verified: a correctly
converted 1 BTC fill now measures
`notional 64000.00, realised 0.000590, modelled 0.000590, ratio 1.000`.

**Bug 2, no adapter.** The engine's callbacks pass a single flat fill;
the journal reader wants a per-leg SUMMARY. Appending the flat row
would have produced a leg the reader silently ignores — a no-op that
reads as "no fees were measured".

The writer lives in `execution_safety_service.realised_fee_capture()`,
one of the three modules the Phase 12 guard permits to import
`execution/`. `paper_trading_service` delegates to it. A test asserts
the boundary holds in both files.

**Effect on the measured tier:** the bogus ratio is gone, and with it
the import-time warning. `fee_rate` holds at the correct 0.00059.

**CORRECTION (2026-10-04, after the commit).** I first reported the
tier as `sufficient: False` with 21 legs — "under the 30 bar, honest".
That was wrong twice over. Re-measuring showed:

- **All 256 rows carry `provenance: None`.** None is
  exchange-reported, so the correct measurement count is **zero**, not
  21 — the reason is `no_measured_legs`, not "insufficient sample".
- My first filter judged a ROW by whichever leg came first. A row holds
  one leg per side of the round trip and each leg has its own notional,
  so `$0.10` test legs survived whenever the row also held a larger
  one. It is now **per leg**, which is the granularity the tier is
  computed at.

So the truthful statement is stronger than the one I made: **the fee
tier is entirely UNMEASURED**, and it will stay at list price until a
real exchange fill exists. That is the correct behaviour — a
paper-engine commission is derived from `config/instruments`, so its
ratio to the model is 1.0 by construction and averaging it in could
only ever reproduce the assumption. `fee_rate('BTCUSD','taker')` =
0.00059 is the safe fallback, not a measurement.

### 17c. Journal contamination — `learning/journal_hygiene.py`

Structural, not a list of known-bad rows (which would go stale
silently). On the fee journal it excludes **136 of 256** rows, and it
filters **per leg**, not per row — see the correction in 17b.

The size test needs BOTH bounds, and the floor is the one that
mattered: the unit-test fills were too *small* ($0.10 notional), not
too large. It also reads the notional nested under `legs.<name>` —
missing that let all 152 unit-test legs through the first version.

### 17d. Collection mode — now admits trades

The confidence floor was **not** the binding gate; two later gates were,
and neither honoured collection mode:

| fix | where |
|---|---|
| TP-distance floor was a hardcoded `0.0045` | `decision_engine.py:867` |
| Fee wall sat in the TP floor's `else` branch, so relaxing the TP floor exposed it as the next blocker | `decision_engine.py:875` |
| Confidence floor routed through one place | `strategy_engine.py` + `decision_engine.py` -> `collection_confidence_floor()` |

Measured on a frozen candle snapshot across 6 symbols x 2 modes:

| | OFF | ON |
|---|---|---|
| `candidate_valid` | **0** | **2** |

`tools/collection_uplift.py` proves its own baseline is deterministic
before reporting a delta. The first version of that harness read the
live archive per subprocess, and two identical OFF runs disagreed by up
to 10 confidence points — it was measuring drift, not the variable.

Remaining blocker is `gate_strategy_invalid_late` (regime alignment and
the TRANSITION ban) — **structural, not economic**, and deliberately
kept.

### 17e. Still not claimed

**$200 by 8 Oct.** Measured edge remains -0.001/trade over 662 trades.
Nothing in this round changes that; these fixes make the data
trustworthy, not the strategy profitable. Collection mode now produces
labelled trades, which is the input the model needs — but the ML model
is still gated at 44 rows against a 0.7635 AUC threshold.

**PAXGUSD** still unmeasured and correctly excluded by
`--require-positive`.

### Gate

`EXIT=1` with exactly one failure — `test_side_divergence_gate`, the
pre-existing short-side true positive. The 46-failure regression is
fully cleared.
