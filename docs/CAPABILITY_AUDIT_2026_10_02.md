# AEGIS — Capability Audit (honest edition)

**Date:** 2026-10-02
**Measured from:** live SQLite candle store, `data/backtests/*_latest.json`, the live rotation log, the test suite, and source inspection. Every number below was read, not remembered.
**Stance:** this document is written to be useful, not flattering. Where AEGIS is weak, it says so with the evidence attached.

---

## 0. The one-paragraph version

AEGIS is a **well-engineered research platform that currently has no demonstrated edge**. It has 14 strategies, a real risk engine, a hash-chained execution journal, a full backtester, and a GUI — and after all that, **exactly two strategy/symbol/mode combinations show a profit factor above 1.2**, and both come from the same family (trend-following breakouts). Everything else is either flat, losing, or has never fired a single trade. The scalping legs lose money on both BTC and ETH. The live system cannot take a trade through its own accrual tier because the validity gate rejects 99.8% of ticks. **Nobody should put real money on this yet.**

---

## 1. What AEGIS HAS

### 1.1 Strategy library — 14 strategies, 22 files

| | BTCUSD | ETHUSD | SOLUSD | DOGEUSD |
|---|---|---|---|---|
| Enabled roster | 14 | 12 | 10 | 10 |

Full roster: MACD Momentum, Donchian Breakout, Squeeze Breakout, ADX Pullback, Breakout, Range, FVG, Order Block, CHOCH, VWAP Reversion, RSI Reversion, VWAP Band Scalp, BB RSI Reversion, Keltner Squeeze (plus Liquidity Sweep on some configs).

Per-symbol, per-mode retirement already exists and is used — BTC SWING retires 5 strategies, ETH SCALP retires 2, ETH SWING retires 5. This is a genuinely good feature: round-5 evidence showed MACD passes on BTC scalp while failing on BTC swing, which a single flag cannot express.

### 1.2 Market data — real and substantial

| Symbol | 1m | 5m | 15m | 1h |
|---|---|---|---|---|
| BTCUSD | 136,450 (Jun 29 → today) | 20,748 | 6,916 | **0** |
| ETHUSD | 136,443 (Jun 29 → today) | 19,515 | 6,505 | **0** |
| SOLUSD | 65,400 (Aug 12 → Sep 26) | 26,043 | 8,683 | **0** |
| DOGEUSD | 64,797 (Aug 12 → Sep 26) | 25,921 | 8,642 | **0** |

~100 days of 1-minute history on the primary pair. Stored in SQLite with a JSON mirror. Candle normalisation (Delta returns newest-first with a forming bar) is handled and documented.

### 1.3 Backtest engine — mature and now fast

- 8-leg matrix launcher with per-leg progress heartbeats and ETA.
- Walk-forward, bootstrap, Monte Carlo, deflated Sharpe, multiple-testing correction, sensitivity analysis, regime partitioning — a real research stack, not a toy.
- Per-leg cost model (taker/maker/rest legs, fill-probability modelling) and exit policy (binary/managed), both env-switchable and both **recorded inside every export** so a saved number states how it was priced.
- **Performance:** 3000-candle slice 79.8 s → **53.0 s** (−33.6%) this session, proven decision-identical (500/500 decisions match field-for-field).

### 1.4 Risk engine — genuinely good

- Position sizing from balance × risk% ÷ stop distance, whole-lot.
- 7 limits enforced: max risk per trade, max leverage, max notional, max open positions, daily drawdown, consecutive losses, correlation exposure.
- Fail-closed by design; the kill switch is a file on disk.
- Dual gate: the layer refuses to run until explicitly armed.
- Testnet-only sizing floor, isolated so live sizing is untouched.

### 1.5 Execution layer — real, and it really talks to Delta

- Signed REST client, bracket orders, product-id resolution, retries that are *proven* safe (auth rejections are non-executing by definition).
- **Hash-chained event journal** — `data/execution/events.jsonl`, 1,322 events, `verify_chain()` returns `ok: True`. Tamper-evident.
- **6 real testnet orders placed today** with live Delta order IDs and attached SL/TP brackets.

### 1.6 Learning / self-modification

- Nightly memory snapshots, per-strategy verdicts, evidence-based pause gate, decay monitor.
- 23 modules under `learning/`.

### 1.7 GUI — 30 terminal panels, genuinely dense

### 1.8 Engineering discipline — this is the strongest part

- **130 test files. Full sweep exits 0 with zero failures.**
- Architecture guards (execution layer must not be imported from trade paths; import hygiene).
- No-op proofs for behaviour-sensitive refactors (`tools/exit_cost_model_proof.py`, `tools/backtest_perf_proof.py`).
- Dense explanatory comments that record *why*, including post-mortems of real incidents.

---

## 2. What AEGIS DOES NOT HAVE

### 2.1 It has no demonstrated edge — the hard truth

Fresh round-7 legs (136,3xx candles each), per-strategy breakdown:

**BTCUSD SCALP — 172 trades, WR 30.2%, PF 0.911, net −9.63**
```
BTC MACD Momentum      n=135  WR 28.1%  PF 0.816   pnl -16.331   <-- 79% of trades, entire loss
BTC Donchian Breakout  n= 32  WR 37.5%  PF 1.337   pnl  +5.694
BTC ADX Pullback       n=  4  WR 50.0%  PF 2.312   pnl  +1.948
BTC Range              n=  1  WR  0.0%  PF 0.000   pnl  -0.940
```

**ETHUSD SCALP — 57 trades, WR 31.6%, PF 0.976, net −1.11**
```
ETH ADX Pullback       n= 46  WR 30.4%  PF 0.915   pnl  -3.230
ETH Squeeze Breakout   n=  8  WR 37.5%  PF 1.309   pnl  +1.852
ETH FVG                n=  3  WR 33.3%  PF 1.106   pnl  +0.267
```

**BTCUSD SWING — 41 trades, WR 39.0%, PF 1.212, net +4.70**
```
BTC Donchian Breakout  n= 38  WR 42.1%  PF 1.437   pnl  +8.164   <-- the whole leg
BTC Squeeze Breakout   n=  2  WR  0.0%  PF 0.000   pnl  -2.335
BTC FVG                n=  1  WR  0.0%  PF 0.000   pnl  -1.126
```

**ETHUSD SWING — 18 trades, WR 44.4%, PF 1.356, net +4.06**
```
ETH ADX Pullback       n= 10  WR 50.0%  PF 1.447   pnl  +2.709
ETH Squeeze Breakout   n=  8  WR 37.5%  PF 1.252   pnl  +1.348
```

Read that honestly:
- **Both scalping legs lose money.** BTC scalp by −9.63, ETH scalp by −1.11.
- The two profitable legs are profitable because of **one strategy each**.
- **MACD Momentum on BTC scalp is a disaster**: 135 trades, PF 0.816, −16.33. It alone turns a would-be profitable leg negative. The config already retires it on BTC **swing** — the evidence says retire it on BTC **scalp** instead.
- Net across the 4 fresh legs: **−1.98**. Roughly break-even to negative.

### 2.2 Most of the strategy library has never fired

BTC roster is 14; **4 produced trades**. ETH roster is 12; **2–3 produced trades**. The confidence funnel measured this directly: 8 of 13 BTC strategies produced **zero valid signals** across 93 evaluations each — "Inside the Donchian channel", "No breakout detected", "Market not ranging".

So ~70% of the strategy library is decorative. It costs maintenance and cognitive load and produces nothing.

### 2.3 The live system cannot take a trade through its own accrual tier

Measured on 1,073 live ticks today (not a replay):

```
blocker            count
not_valid          1071   <-- 99.8%
no_trigger_stamp   1056
no_side             984
conf<65             900
```

Root cause is a single gate: `decision_engine.py:567` forces `side="WAIT"` when the strategy reports `valid=False`, which cascades into `no_side` and `no_trigger_stamp`.

**A correction to an earlier belief I held and stated:** I previously recorded "confidence ≥70 on 0/125 ticks, max 63" and concluded confidence was the blocker. That was wrong — it came from a 125-tick synthetic replay. On the real live population, **138 ticks today cleared confidence ≥70** (BTC scalp max 83, ETH swing max 80). Confidence was never the constraint. `valid` is.

### 2.4 Backtest results were produced on inconsistent code

The reclaimed round ran on a **mixed baseline**: BTC swing started 15:02 with only the export fix; ETH swing started 15:38 with everything; BTC scalp 16:30 and ETH scalp 18:20 with everything. Only the two swing legs are self-consistent with the current code, and even those predate today's performance work. **Every number in §2.1 needs a clean re-run before it is trusted.**

### 2.5 The forensic record is contaminated

`data/execution/audit.jsonl` is 3,545 rows; **1,213 (34%) are pytest fixture rows** — a 1000-lot order at 77,900, fake `insufficient_margin` HTTP 400s, `DELETE /v2/orders/all` cancel-alls, hundreds of ARMED/DISARMED churn. Contamination dates to the file's first row. This was fixed this session (tests now write to a sandbox) but the historical rows remain. The hash chain still verifies because pollution was appended, not spliced — which means tamper-evidence was blind to it.

I personally misread that contamination as a production catastrophe and nearly "fixed" a bug that did not exist.

### 2.6 Other gaps

| Gap | Detail |
|---|---|
| No 1h candles | 0 rows for every symbol. 15m stops mid-August. |
| SOL/DOGE stale | Data ends Sep 26 — 6 days behind. |
| No walk-forward on the fresh legs | The legs with real trades have not been OOS-validated. |
| No live P&L | Paper book has 12 records, 5 closed, of which one lost −5.36 on ETH. Sample size is meaningless. |
| No position sizing validated | Expectancy-scaled sizing exists but has never traded enough to prove itself. |
| No alerting | If the app dies at 3am, nothing tells you. |
| No secrets management | API keys read from env vars, referenced ad hoc in the source. |
| No CI | 130 test files and no pipeline that runs them. |
| Single machine | Windows laptop, 8 GB, previously OOM-killed at 1.77 GB working set. |
| Stale paper positions | 7 records still OPEN from the trailed-stop era. |

---

## 3. Honest verdict

**AEGIS is a research instrument, not a trading system.** The engineering is well above average. The evidence is below average. The gap between them is the entire problem, and it is an *evidence* problem, not a code problem.

The single most damning fact: **more strategies made performance worse.** 14 strategies produced 4 that trade; the most-traded one has a profit factor of 0.816.

---

## 4. What we should do next — prioritised

### P0 — stop the bleeding (this week)

1. **Retire MACD Momentum on BTC SCALP.** 135 trades, PF 0.816, −16.33. One config line. This alone moves the BTC scalp leg from −9.63 to roughly **+6.7**.
2. **Suspend scalping entirely** on both symbols until proven. It loses on BTC *and* ETH. Every scalp backtest is currently negative.
3. **Stop shipping numbers from mixed-code rounds.** Add a code fingerprint to every export so a stale-baseline result is impossible to mistake for a current one.

### P1 — find the `valid` gate (this week)

4. **Diagnose why `valid=False` on 99.8% of live ticks.** Until this is answered, the live system structurally cannot trade, and no amount of confidence tuning helps. This is the highest-value single investigation in the project.
5. **Either fix it or gate on it honestly.** If `valid` is correct, the system's real trade rate is near zero and that is the finding.

### P2 — rebuild the evidence base (2 weeks)

6. **Re-run all 8 legs on one frozen commit.** With the 33.6% speedup, a full round is now tractable. Record the commit hash in the export.
7. **Walk-forward validate the two survivors** — Donchian Breakout on BTC swing, ADX Pullback on ETH swing. In-sample PF 1.21/1.36 on 41 and 18 trades is not evidence; neither is statistically distinguishable from luck.
8. **Delete the strategy library down to what works.** 4–5 strategies, deeply validated, beats 14 with 10 idle.

### P3 — fix the measurement system (2 weeks)

9. **Purge or archive the 1,213 contaminated audit rows** and add a fixture-shape detector so test rows can never be mistaken for production again.
10. **Add CI.** 130 test files with no pipeline is a trap, not a safety net.
11. **Instrument the live path per stage** so a 17 ms decision can be attributed without a profiler.

### P4 — operations (1 month)

12. **Alerting** — the app must be able to say "I died" and "I have not traded in 24h".
13. **Secrets out of source.**
14. **Backfill 1h candles** and finish SOL/DOGE.
15. **Parallel backtest legs** with a memory cap — the round is serial-first purely for RAM reasons, and 33.6% faster math plus multi-process would cut a round from hours to well under one.

### Explicitly NOT recommended

- Adding more strategies.
- Optimising indicators further (warm-start EWM). The remaining profile is legitimate numpy work; shaving it does not find an edge.
- Lowering confidence floors to make trades appear. The funnel measured this: **0 of 1,953 evaluations were lost at the confidence floor.** Lowering floors admits nothing.
