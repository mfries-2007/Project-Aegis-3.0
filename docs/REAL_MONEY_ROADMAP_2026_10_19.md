# Exact roadmap — real money, funding goal, and "every market condition"

**Written 2026-10-19.** This file replaces the *planning* half of
`docs/FUNDING_PLAN_2026_10_14.md`, `docs/GO_LIVE_2026_10_31.md` and
`docs/REAL_MONEY_FARMING_OBSTRUCTION_LEDGER_2026_10_18.md`. Those files
remain the history; this is the current order of work, with measured
starting numbers and dated gates.

No gate is lowered here. `LIVE_ALLOWED` stays `False`; nothing in this
document enables an order.

---

## 0. The answer in six lines

1. The funding goal in the app is **$20** (`data/funding_goal.json`).
   The wallet is **$0.80** today. That is **25× in 220 days**, or
   **+56%/month compounded with no losing month**. The evidence does not
   support that and strategy work cannot create it.
2. **$19.20 deposited today completes the goal.** If the goal is
   mandatory, that is the only honest completion path. Trading's job is
   then to *not lose it* and add a measured increment.
3. The full ladder to **$227** is **284×**, or **+118%/month** from
   $0.80. A **$130 deposit plus +8%/month** reaches it. Again: deposit
   first, edge second.
4. The binding trading blocker is **not capital**. Measured on a $999
   test balance: **0 `execution_ready` in 138 ticks**, 99.3%
   `no_valid_candidate`. Funding clears exactly one refusal and none of
   the strategy cluster.
5. "Tested for every market condition" was **impossible with the data
   on disk** on 2026-10-19 morning: one 91-day bull run, and XRP's JSON
   backup held 17 hours. **Fixed the same day:** 1h history from Feb 2024
   (BTC/ETH) and Dec 2024 (XRP/DOGE/SOL) is now in the archive, and the
   measured coverage is in `docs/CONDITION_COVERAGE_2026_10_19.md`.
6. **Cloudflare is not necessary.** The deployed site is a 22-byte
   placeholder that cannot run the bot. Details in §8.

---

## 1. Measured starting point (2026-10-19, from disk)

| Item | Value | Source |
|---|---|---|
| Wallet approved to trade | **$0.80** | `data/active_wallet.json` |
| Funding goal | **$20.00** ("Collecting Principal Amount") | `data/funding_goal.json` |
| Deadline | **2027-05-27** (220 days / 7.23 months) | `docs/FUNDING_PLAN_2026_10_14.md` |
| Live keys | all absent; `LIVE_ALLOWED=False` | env + audit |
| Testnet preflight | **PASS 7/7** (2026-10-19, after clock correction) | `tools/demo_autopilot --preflight-only` |
| `execution_ready` | **0 / 138 in a 20 h window**, but **12 over 7 days on 4 days** at production cadence — see §1.5 | ledger 2026-10-18 + this session |
| Evidence cells at the full bar | **0 / 40** | `GO_LIVE_2026_10_31.md` |
| In-scope cells clearing the expectancy bar | **3 of 4**; XRPUSD SCALP fails (−0.0274) | `VERIFIED_REMAINING_WORK_2026_10_15.md` §1.2 |

### Latest per-symbol exports (aggregate, all strategies, not OOS)

| Export | n | WR | PF | Expectancy (R) | Fee share of move |
|---|---:|---:|---:|---:|---:|
| XRPUSD SWING | 37 | 32.4% | 0.96 | **−0.068** | **125%** |
| XRPUSD SCALP | 43 | 27.9% | 0.92 | **−0.135** | **196%** |
| BTCUSD SWING | 47 | 34.0% | 0.89 | −0.067 | 209% |
| DOGEUSD SWING | 88 | 35.2% | 1.14 | +0.057 | 52% |
| DOGEUSD SCALP | 127 | 33.9% | 1.11 | +0.050 | 65% |
| ETHUSD SWING | 19 | 42.1% | 1.26 | +0.169 | 47% |
| SOLUSD SCALP | 106 | 33.0% | 1.11 | +0.089 | 64% |

Read this table with two eyes. It says an edge may exist (three cells
above PF 1.1), and it says the instrument the $20 account can actually
trade — XRP — is the one where **fees exceed the average move**. That is
a geometry problem, not a tuning problem: a round trip costs **0.118%**
(taker 0.05% × 2 + 18% GST) and XRP's average 1m move is smaller.

### Corrections to older docs (they matter, because the plan was built on them)

- **The `--balance` clip is fixed.** `app/services/analysis_service.py`
  skips the wallet rail when `backtest=True` (since 2026-10-08). The
  $999 / 0-ready measurement is therefore real, not a cosmetic rail.
  `REAL_MONEY_READINESS_CHECKLIST.md` and the 10-18 ledger still call it
  cosmetic; they are stale.
- **"0/40" and "3/4" are different bars, both true.** 3 of 4 in-scope
  cells clear the expectancy/`P(exp≤0)` bar; 0 of 40 clear the full
  evidence bar (n≥50, 80% OOS WR, ≥3 disjoint windows). Do not quote one
  as the other.
- **The XRP JSON backup is not the archive.** `data/candles/XRPUSD/1m.json`
  holds **1,017 bars**, but SQLite (the primary store) holds **65,681 1m
  bars** (~45.6 days). The 1h series was missing for XRP and stopped on
  2026-10-04 for the others. Both were rebuilt on 2026-10-19.

### 1.5 Throughput: measured, and no longer zero

The "0 `execution_ready` / 138 ticks" result reproduces **only** on a
20-hour window with sparse sampling. At the cadence the live loop
actually uses (every closed 1m bar), XRPUSD SWING at the real $20
balance produces ready ticks on **4 separate days**:

| Window | Stride | Ticks | Ready | Days with ready |
|---|---:|---:|---:|---|
| 20 h | 8 | 138 | **0** | — |
| 3 days | 1 | 4,220 | **5** | Oct 17 |
| 7 days | 1 | 9,980 | **12** | Oct 13, 15, 16, 17 |
| 14 days | 16 | 1,254 | **2** | Oct 10, Oct 16 |

Ready confidence 78–85; verdicts **8 HIGH CONVICTION + 4 GOOD**. The
funnel is unchanged and still the real constraint: **93.4%
`no_valid_candidate`** (entry supply), 6.5% valid-but-ungraded.

Two defects made the zero look structural:

1. **The diagnosis harness could not produce MTF confirmation.** The
tools called `analyze()` without 5m/15m summaries, so `mtf` was pinned
false and `execution_ready` was structurally unreachable. Production
already passed them; `tools/diagnosis_context.py` now gives the tools
production parity (landed 2026-10-17, guarded by
`tests/test_diagnosis_parity.py`).
2. **The default sample was 20 hours at stride 8.** A single-bar ready
state is missed 7 times in 8, and a 20-hour window can only ever count
one day. The tool now prints `WINDOW TOO SHORT` / `SPARSE SAMPLING` and
lists the ready timestamps, so a 20-hour zero cannot be quoted as
"zero throughput" again.

**What this proves and what it does not.** It proves the decision path
produces `execution_ready` candidates on more than three separate days
at production cadence, which was the criterion. It does **not** prove
the live loop can arm: the testnet preflight is still red on
`ip_not_whitelisted_for_api_key`, which is an operator/venue action. And
1.7 ready ticks/day is still sparse; the next lever is entry supply
(93.4% of ticks have no direction), not a threshold.

Log: `backtest_output/xrp_ready_7d_stride1.log`.

### 1.6 Gate 0 — green 2026-10-19

`tools/demo_autopilot --preflight-only` now reports **7/7 passed**:
credentials, public API, authenticated API (testnet wallet $131.94),
balance, roster, instrument specs and candle archives.

The blocker had moved since 10-18. It was no longer the IP allowlist:
**every signed call was rejected with `expired_signature` at a constant
11-second offset** (15/15 attempts across three preflight runs). The
client's comment claimed this was random testnet flakiness inside a
5-minute window; a constant offset is not random, and the window
assumption was wrong for this venue. `ExchangeClient` now reads
`server_time` from the 401 body, learns the offset, and signs the retry
on the venue's clock. Pinned by `tests/test_exchange_clock_skew.py`.

Why this matters more than it looks: an auth failure and a strategy
that never fires both present as **zero orders**. Gate 0 is the control
that tells them apart, and it is now green.

### 1.7 The live-opening gate — opened narrowly, 2026-10-19

The keys were never the last blocker. `OrderManager` refuses **every**
live opening order:

> Live opening orders are disabled until the authorized XRP SWING Order
> Block scope and per-order operator confirmation are enforced.

That refusal named a requirement nothing implemented, so the only
reachable states were "no live trade" and "delete the guard". Both are
wrong. It is now implemented:

| Piece | What it enforces |
|---|---|
| `execution/live_scope.py` | XRPUSD **∩** `LIVE_SYMBOL_ALLOWLIST`, `SWING`, strategy matching "order block". Widened 2026-10-19 to DOGEUSD and ETHUSD on the operator's written instruction (see §1.9). BTC/SOL/PAXG, SCALP and momentum are refused. |
| Per-order phrase | `CONFIRM XRPUSD BUY 1L @1.3006 SL1.2967 TP1.3119` — derived from **this** order's side, lots, entry, stop and target. A phrase from another ticket is refused. |
| `tools/live_trade.py` | One shot. Dry-run by default. Requires `execution_ready`, refuses a bar older than 180 s, prints the ticket, and with `--place` requires the typed phrase before sending. Market entry is immediately followed by a real reduce-only stop and target; if the stop fails, it flattens and says so. `--watch N` re-analyses every N seconds and **never places**. |

Verified on the live venue: wallet read **$0.85**, book flat, kill
switch resting. All three symbols reach the decision gate and stop
there — **no tick was `execution_ready`**, so no order was possible and
none was sent.

The wall that stays: no unattended placing (`--watch` and `--place` are
refused together), no lot above 1, no decision on a stale archive
(180 s bar-age budget, the scanner's own), no order the liquidation
guard vetoes. `tests/test_live_scope.py` pins the refusals.

### 1.8 "$0.85 → $3–4 in a few trades" — the arithmetic

Measured at the live price (XRP ≈ $1.302, 2026-10-19):

| Quantity | Value |
|---|---|
| 1 XRP lot | 1 unit = **$1.302 notional** |
| Round-trip taker fee (+18% GST) | $0.00154 = **0.18% of the wallet** |
| Stop at the 0.30% floor | $0.0039 = **0.46% of the wallet** |
| Fee as a share of that stop | **39%** |
| 2%-risk sizing at a 0.30% stop | ≈ 4–6 lots, effective leverage ≈ 6× |

At 2% risk and a 3R target, a win adds ≈ 6%. Reaching $3.40 from
$0.85 is +300%, i.e. **≈ 24 net wins in a row before a single loss**.
That is the honest shape of the plan, and it is why the roadmap says
rungs are bought with deposits, not with trades.

What 100× would change: nothing about the dollars per win — size is set
by risk, not margin (see `docs/LEVERAGE_DEVIATION_100X_2026_10_18.md`).
It only reduces the margin lockup. Sizing UP to 100× notional instead
puts liquidation ~0.5% from entry, inside the stop: the liquidation
guard refuses that order, by design.

### 1.9 Operator decision, 2026-10-19 — universe widened, signal required

Asked which cells to arm, the operator chose **XRPUSD + DOGEUSD +
ETHUSD**, and chose to wait for a real signal rather than trade an
unready tick. Both were recorded and implemented:

| Fact | Value |
|---|---|
| `LIVE_SYMBOL_ALLOWLIST` | `("XRPUSD", "DOGEUSD", "ETHUSD")` — edited 2026-10-19 on the operator's instruction, after the wallet, lot sizes and fee math were shown |
| `LIVE_OPENING_SYMBOLS` | same three, still intersected with the allowlist so neither list alone can widen the other |
| `tests/test_live_symbol_allowlist.py` | re-pinned to the three; BTC/SOL/PAXG still refused |
| Second question | **wait for a signal** — `--watch N` was added for exactly that, and `--watch` + `--place` is refused, so waiting can never become unattended trading |

**Current status, 2026-10-20:** following the failed section 4.2 baseline,
XRPUSD live openings are suspended in `execution/live_scope.py` until a
strategy cell passes the evidence gate. Paper/backtest evaluation remains
unchanged. DOGEUSD and ETHUSD remain in the live scope; their automated
Order Block candidates are still disabled, while manual tickets remain
subject to per-order confirmation and risk checks. This supersedes only the
XRP inclusion in the earlier scope decision; the allowlist and reduce-only
exit behavior are unchanged.

The numbers the operator was shown before choosing (XRP $0.85 wallet):

| Symbol | Min lot | Notional at 1 lot | Round-trip fee | 1% adverse move |
|---|---|---|---|---|
| XRPUSD | 1 XRP | ≈ **$1.30** | $0.0015 (0.18% of wallet) | 1.5% of wallet |
| DOGEUSD | 100 DOGE | ≈ **$20** | $0.024 (2.8% of wallet) | 23% of wallet |
| ETHUSD | 0.01 ETH | ≈ **$40** | $0.047 (5.5% of wallet) | 47% of wallet |

ETH on a $0.85 wallet is a position whose *second* percentage-point of
adverse move is roughly half the account. That is the operator's call,
made after the number was in front of them; it is recorded here so the
later review can see the choice was informed rather than silent.

---

## 2. Funding arithmetic, exactly

| Path | Required | Verdict |
|---|---|---|
| Deposit only | **$19.20 today** | Completes $20. Zero risk. |
| Trading only | +56.1%/month × 7.23 months, no losing month | Not supported by any measured cell |
| Deposit + 8%/month | deposit **$11.47** | $20 on 27 May |
| Deposit + 5%/month | deposit **$14.05** | $20 on 27 May |
| Deposit + 2%/month | deposit **$17.33** | $20 on 27 May |
| Full ladder $227, trading only | +118.4%/month | Not achievable |
| Full ladder $227, deposit + 8%/month | deposit **$130** | ~$225 on 27 May |

**Rule that follows:** rungs are bought with deposits. The account's
contribution is a *measured* increment, and the first measured increment
must come from a cell that passes §5. Until then, the correct trade count
is zero.

The ladder's price list is in `docs/FUNDING_PLAN_2026_10_14.md`; do not
reorder it (buying a rung removes the cash that the next rung compounds
on).

---

## 3. What "every possible market condition" actually means

You cannot test every possible path. You can test a **fixed, pre-declared
condition set**, require a minimum sample in each, and **refuse to trade
conditions that were never measured**. That last part is the honest
substitute for "works everywhere".

### 3.1 Tier A — the six conditions every cell must answer

These are the engine's own vocabulary (`decision/market_regime.py`,
`decision/market_state.py`), not a second classifier.

| # | Condition | Definition (engine labels) | Why it is in the set |
|---|---|---|---|
| A1 | **TRENDING_BULL** | `TRENDING_BULL` + strength STRONG/MODERATE ⇒ EXPANSION | Most of the current corpus |
| A2 | **TRENDING_BEAR** | `TRENDING_BEAR` + strength STRONG/MODERATE | Present 2026-01→06 only if longer history is loaded |
| A3 | **RANGING, low vol** | `RANGING`, ATR ≤ 40th percentile of trailing 30d | Where breakout systems bleed |
| A4 | **RANGING, high vol** | `RANGING`, ATR > 60th percentile | Where mean-reversion either earns or dies |
| A5 | **VOLATILE / shock** | `VOLATILE`, or any 1h move in the top 1% of the window | Stops, slippage, liquidation |
| A6 | **TRANSITION** | ADX 20–25, neither trend nor range | Most live ticks historically |

### 3.2 Tier B — reported, not required

Session (Asia / London / US / overlap), funding-rate extremes, weekend
liquidity, post-liquidation window, and direction (long/short) inside
each Tier A condition. These are reported per cell; they do not gate a
strategy on their own, because splitting 6 conditions × 4 sessions × 2
directions produces cells too small to prove anything.

### 3.3 Coverage rule

- Each `(symbol, mode)` must have **≥ 500 bars** in each Tier A condition
  in the development window, or that condition is marked **UNTESTED**.
- A cell with an UNTESTED condition may still ship, but it **must abstain**
  in that condition (§6, B4). Abstention is allowed; pretending is not.
- The evidence report must print the bar count and trade count for all
  six conditions, including zeros. A missing row is a failed report.

### 3.4 What the data on disk can prove today

1m archive, from SQLite (2026-10-19):

| Symbol | Days | Total return |
|---|---:|---:|
| BTCUSD | 112.2 | +35.2% |
| ETHUSD | 112.2 | +50.7% |
| SOLUSD | 107.1 | +28.3% |
| DOGEUSD | 107.1 | +2.8% |
| XRPUSD | **45.6** | **−9.6%** |

The 1m window is therefore bull/flat with one bear segment (XRP). The
**1h corpus acquired today** is the multi-regime one: 2024-02 → 2026-10
for BTC/ETH and 2024-12 → 2026-10 for XRP/DOGE/SOL, with TRENDING_BULL
35–42% and TRENDING_BEAR 40–48% of bars. Measured coverage and the two
conditions that remain UNTESTED are in
`docs/CONDITION_COVERAGE_2026_10_19.md`. Public API depth measured today:

- `BTCUSD`, `ETHUSD` 1h: available from **~2024-02-01**.
- `XRPUSD`, `DOGEUSD`, `SOLUSD` 1h: available from **at least 2025-01-01**.
- No API key required (`/v2/history/candles` is public).

So 21–32 months, including the 2025 top, the 2026 decline to ~$67k and
the recovery, **is now in the archive** (acquired 2026-10-19). That was
step 1 of the build and it is done.

---

## 4. The test protocol (pre-registered, no moving goalposts)

### 4.1 Windows

| Window | Dates | Use |
|---|---|---|
| **Development** | 2024-02-01 → 2025-12-31 | Parameters may be fitted here |
| **Validation (bear/range)** | 2026-01-01 → 2026-06-30 | Read once; no fitting |
| **Holdout (bull)** | 2026-07-01 → 2026-10-19 | Read once, at the end; no fitting |

A cell must pass **both** validation and holdout. A parameter set chosen
after looking at either is disqualified and recorded as a failed attempt
in the experiment registry.

### 4.2 Per-cell pass bar

All of these, on out-of-sample trades only:

1. **n ≥ 100** OOS trades, and **n ≥ 30** in each Tier A condition that
   is not marked UNTESTED.
2. **Expectancy ≥ +0.05R after fees.**
3. **Profit factor ≥ 1.15.**
4. **Bootstrap 95% CI lower bound on expectancy > 0** (`backtesting/bootstrap.py`).
5. **P(expectancy ≤ 0) ≤ 0.20** (existing cell-export bar).
6. **Max drawdown ≤ 20%** of the tested balance.
7. **No landmine bucket:** no Tier A condition with n ≥ 20 may have
   expectancy < −0.15R. A cell that makes money in A1 and bleeds in A5
   has not passed; it has found a filter.
8. **Fees ×1.5 and slippage +1 tick each side:** PF must stay > 1.00.
9. **1-candle signal delay:** PF must stay > 1.00.
10. **Parameter neighbourhood ±20%:** expectancy stays > 0
    (`backtesting/sensitivity.py`).
11. **Deflated Sharpe** computed with the true trial count from the
    experiment registry; **PBO ≤ 0.25**.

A cell that fails **any** line is not live-eligible, regardless of how
good its equity curve looks.

### 4.3 Throughput bar (the one that is currently zero)

On the live loop, with the real wallet balance and the real feed:

- **≥ 1 `execution_ready` candidate per day on ≥ 3 separate days**, and
- **≥ 1 closed demo trade per week** for two consecutive weeks.

Backtest entries do not count toward this. It is measured by
`tools/execution_ready_diagnosis.py` with the condition label attached.

### 4.4 Rebuild rule — "if it fails, refine and rebuild" with a stop

This is where most projects destroy themselves: unlimited retries on the
same data. The limit here is explicit.

- **Maximum 2 rebuild attempts per cell.** After the second failure the
  cell is **RETIRED** and recorded; no third attempt without a new market
  regime arriving in the data.
- Each attempt requires a written hypothesis naming **one** cause:
  entry supply, fee geometry, stop placement, or regime mismatch. One
  change per attempt. The hypothesis is written **before** the run.
- Each attempt is evaluated on data that attempt has never seen (the next
  walk-forward fold), and every attempt increments the multiple-testing
  count used by the deflated Sharpe.
- Only **one strategy family is in rebuild at a time** (8 GB laptop, and it
  keeps the trial count honest).
- A rebuilt strategy that passes only in A1 is **not** a pass; it is a
  regime-filtered strategy and must ship with the abstention gate.

---

## 5. What to build — only these six things

Everything else is already in the tree. Estimated total: **~4.5 engineer-days**,
then measurement runs.

| # | Build | Why it is necessary | Acceptance test |
|---|---|---|---|
| **B1** | **Corpus acquisition.** ✅ **DONE 2026-10-19.** `tools/backfill_candles.py` now takes `--start/--end` and sizes its request by BARS. 1h acquired: BTC 23,749 / ETH 23,474 / XRP-DOGE-SOL 15,734 each, 99.2–99.8% coverage. | Without multi-regime history, §3 is unanswerable. | Re-run the command in §9; gap report < 0.5%. ✅ re-run 2026-10-20: `data/reports/b1_gap_closure_2026_10_20.md` — 5m/1m/1h all 100% of venue-served bars; residuals are 0-row venue responses (BTC 1h pre-09:00-2024-02-01, ETH 1h pre-08:00-2024-02-06). |
| **B2** | **`tools/condition_coverage.py`.** ✅ **DONE 2026-10-19.** Labels every bar with `market_intelligence` + `MarketState`; 97.5% agreement with the real engine on 40 samples per symbol; reports the six conditions plus a top-1% ATR shock overlay. | This is the file that turns "every market condition" into a number. | `tests/test_condition_coverage.py`; report in `data/reports/condition_coverage_{1h,1m}_2026-10-19.json`. |
| **B3** | **`backtesting/condition_matrix.py`.** ✅ **DONE 2026-10-20.** `attach_condition_matrix` is called from `backtesting/run_export.py::save_run_export`, so every candle-carrying run writes the slice; first real run landed `data/backtests/ETHUSD_SWING_latest.json` (17:55 IST, all six Tier A rows incl. zeros, `expectancy_r`/`expectancy_ci_lower`/`p_expectancy_leq_zero` per cell, landmine `failed: false`). | Per-condition evidence is the deliverable; no new backtest engine. | A run writes `condition_matrix` into the export with n/WR/PF/expectancy/CI per Tier A cell; a deliberately bad fixture fails the landmine check. |
| **B4** | **Regime abstention.** ✅ **DONE 2026-10-20.** Built as the sibling `decision/condition_abstention.py`: `evaluate()` refuses when the cell's condition is UNTESTED or below the measured policy bar, fail-closed, wired into `decision/decision_engine.py` with funnel counter `gate_condition_abstention`; policy artifact `data/reports/condition_abstention_policy.json` records A5 (VOLATILE) and A6 (TRANSITION) as UNTESTED — 0 bars on all five symbols. | This is what makes "we didn't test that market" safe instead of invisible. | `tests/test_condition_abstention.py` (18 green, 2026-10-20): a cell with condition A5 UNTESTED produces no entry in A5, and the refusal is counted in the funnel. |
| **B5** | **Throughput per condition.** ✅ **DONE 2026-10-19.** Add the condition label to `tools/execution_ready_diagnosis.py` funnel rows; emit a dated 3-day readiness count. | Go/No-Go criterion #1 needs dates, not one total. | Two runs on different dates produce a report with per-day counts and condition labels. |
| **B6** | **Operator pack + Go/No-Go sheet.** ✅ **DONE 2026-10-19.** Fill `docs/OPERATOR_PACK_2026_10_15.md` with the real numbers from B2–B5; write the signature lines. | The last two Go/No-Go criteria are operator actions; they need a form. | Pack contains seed, allowlist, caps, stop rules, kill-switch drill, and the measured evidence table. |

### Explicitly NOT building now

| Not built | Why |
|---|---|
| Any new strategy | The roster is not the constraint; entry supply and fee geometry are. Adding strategies multiplies the trial count before any cell passes. |
| ML / trainer changes | `KEEP`, OOS AUC 0.426 < 0.55. It has no weight in the decision path and does not unblock throughput. |
| A Cloudflare/web dashboard | §8. |
| More symbols | XRP/DOGE are the in-scope pair; adding symbols adds data debt and no capital. |
| Maker-entry work | HELD on measured maker evidence; it is the unlock for the fee wall, but only after a cell clears §4.2. |
| UI / terminal work | Not on the critical path. |
| Language rewrite / numba in the decision path | Banned by `Decisions.md`. |

---

## 6. Cloudflare — what it is, and whether it is necessary

### What exists (measured today)

| Item | State |
|---|---|
| Sites project | **"Aegis Live Trading"**, id `79341518-06cd-4bb8-9428-9e0bf0870673` |
| Preview | deployed 2026-10-19 14:36 UTC, public URL, returns `200 text/plain` |
| Production | deployed 2026-10-19 14:32 UTC, public URL, returns `200 text/plain` |
| Body served | **`Aegis Live Trading Bot`** — 22 bytes, from `worker.js` |
| Storage | D1 `DB` and R2 `FILES` provisioned, **0 rows / 0 objects** |
| Auth | production has a Freebuff OIDC client configured, but the worker never calls it — the page is public |
| Connection to the bot | **none.** `public/` is empty; `my-worker-project/wrangler.toml` has `account_id = "YOUR_CLOUDFLARE_ACCOUNT_ID"` and a stale `APP_ORIGIN` |

### Is it necessary? No.

- Workers run JavaScript/WASM. They cannot run the Python engine, the
  Qt app, SQLite, or a long-lived event loop. The bot trades from this
  laptop against Delta's REST API; an edge worker is not an intermediary
  the order path needs.
- Putting it on the order path would put venue credentials in a public
  edge runtime and create a second place where "live" can be switched on
  — the exact thing the three-key design exists to prevent.
- It is not needed for funding, backtesting, or the Go/No-Go.

### What to do with it

1. **Do not** put API keys, the kill switch, or order endpoints in it.
2. Either **unpublish preview + production** (Sites → Unpublish; keeps
   code/data/URL, stops serving in ~30 s), or keep it as a **read-only**
   status page — last heartbeat, open positions, PnL, kill-switch state —
   fed by a signed snapshot you upload. No writes, no credentials, auth on.
3. Before any real money, rename it or take it offline: a public page
   called "Aegis Live Trading" is a disclosure you do not need.

**Verdict:** the Cloudflare deployment was a detour. It costs nothing on
the free tier, but it is not on the roadmap and should not be extended
until the live path works.

---

## 7. Dated plan

### Phase 0 — unblock and measure (Oct 19–21)

| Day | Work | Owner |
|---|---|---|
| **Oct 19** | Request the host's public IP on the Delta **testnet** key allowlist; start B1 corpus acquisition in the background; confirm the $999 balance rail is not clipped (verified in §1) | Operator + agent |
| **Oct 20** | B2 coverage report; B1 gap closure; record Tier A counts. If A2/A5 have no data, stop and say so | Agent |
| **Oct 21** | ✅ **DONE early, 2026-10-20.** Baseline matrix run on all four cells (all launchers EXIT=0, log `data/backtests/baseline_matrix_2026_10_20.log`); `condition_matrix` lands in every export (B3 acceptance). §4.2 re-run via new `tools/section_42_eval.py` (+10 tests): **0 of 4 cells pass; every cell FAIL** — DOGE SWING's rebuild trips the line-7 landmine (TRENDING_BEAR n=54, −0.1574R); L8/L9/L11 UNMEASURED (stress runs + true-trial DSR owed). Full report: `data/reports/section_42_baseline_2026_10_20.md` | Agent |

**Gate 0 (Oct 21):** preflight authenticated-api = OK, and §3.3 coverage
report exists. If either fails, the schedule below does not start.

### Phase 1 — first rebuild (Oct 22–25)

- Pick the **two** cells with the best measured expectancy and data
  coverage (likely DOGE SWING and ETH SWING; XRP only if B1 closed its
  data gap).
- Rebuild attempt **#1** on one cell at a time, hypothesis-first.
- Re-run the full §4.2 bar, including stress and the landmine check.

### Phase 2 — Go/No-Go #1 (Oct 26)

Criteria are unchanged from `GO_LIVE_2026_10_31.md`, with §4 substituted
for "the evidence bar":

1. ≥1 cell passes §4.2 on validation **and** holdout.
2. Throughput §4.3 met on ≥3 separate days.
3. Testnet rehearsal passes on final config; risk-gate refusals proven
   by negative tests.
4. Live product IDs verified from the prod endpoint; latency recorded.
5. Operator pack complete; kill-switch drill signed.
6. Operator signs: seed, allowlist, caps, manual-confirm vs automation.

**If GO:** Oct 27 micro-pilot — one cell, one lot, one position, manual
confirm per order, daily loss cap, 3-loss stop, bracket mandatory.
**If NO-GO (likely on current numbers):** no live order; second review
**2026-11-07**, which `Phases.md` Step E already allows.

### Phase 3 — second rebuild or retire (Oct 28–Nov 6)

- Rebuild attempt **#2** on the same cell, or move to the second cell.
- Anything that fails attempt #2 is retired with its numbers recorded.

### Phase 4 — micro-live (Nov 8–30, only after a GO)

- Cap: $20 of capital, 1 lot, 1 position, manual confirm.
- Measure 100 OOS live trades. Stop rules: 3 consecutive losses, −10%
  day, any order without a bracket, any feed-stale entry.
- If live expectancy < 0 after 50 trades, stop and return to research.

### Phase 5 — funding (now → 2027-05-27)

- **Today:** deposit $19.20 → the $20 goal is complete regardless of
  trading.
- Trading contributes only what §4.2 measures. If the measured increment
  is +2%/month, the ladder is still reachable by deposits; if it is 0,
  the ladder is still reachable by deposits.
- Re-check the ladder prices before buying any rung; they are one-day
  listings and do not include tax or shipping.

---

## 8. Stop rules (the part that protects the money)

1. **No live order** until Phase 2 returns GO and all three keys are
   deliberately set by the operator in that session.
2. **No size increase** above 1 lot / 1 position until 100 OOS live
   trades exist.
3. **Any** live order without a bracket, or with a stop outside
   liquidation, is a hard halt.
4. **3 consecutive losses** or **−10% day** halts the run (already
   implemented; keep the drills green).
5. **No threshold is lowered to force a trade.** Confidence floors,
   `--require-positive`, and the fee wall stay where they are.
6. **If no cell passes §4.2 by 2026-12-31**, stop live-trading work. The
   $20 goal is then a deposit, and the system stays on paper. This is a
   legitimate outcome, not a failure to be engineered around.
7. **Do not re-use a holdout.** Reading the holdout twice makes it
   training data. If it is read, record it and extend the corpus before
   the next attempt.

---

## 9. Commands (copy-paste)

```bash
# 0. Safety state — expect LIVE_ALLOWED absent, no keys
python -X utf8 -m tools.golive_day_runbook --check   # if present; otherwise read audit tail

# 1. Corpus (public endpoint, no key)
python -X utf8 -m tools.backfill_candles --symbols BTCUSD,ETHUSD --resolution 1h --start 2024-02-01
python -X utf8 -m tools.backfill_candles --symbols XRPUSD,DOGEUSD,SOLUSD --resolution 1h --start 2025-01-01
python -X utf8 -m tools.backfill_candles --symbols BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD --resolution 5m --days 400
python -X utf8 -m tools.backfill_candles --symbols BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD --resolution 1m --days 120

# 2. Coverage (B2)
python -X utf8 -m tools.condition_coverage --symbols BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD

# 3. Throughput with condition labels (B5)
python -X utf8 -m tools.execution_ready_diagnosis --symbol XRPUSD --mode SWING --balance 999 --candles 7000 --stride 50

# 4. Testnet preflight (the gate that is currently red)
python -X utf8 -m tools.demo_autopilot --preflight-only

# 5. Source integrity before any commit
python -m core.syntax_verify
```

---

## 10. One paragraph to remember

The system is not one deposit away from trading, and it is not one
strategy away from an edge. It is **one data set and one honest
measurement** away from knowing whether an edge exists at all. Buy the
data breadth first (free, public, one day), measure per condition,
rebuild twice at most, and let the cells that fail die. The $20 goal is
completed by a $19.20 deposit; the trading account's job is to prove it
deserves more than that before it gets more than that.
