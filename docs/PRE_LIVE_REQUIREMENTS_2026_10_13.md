# Pre-live requirements — consolidated, and why the 8 October target was missed

**Compiled 2026-10-13.** Sources consolidated here:
`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md` (Gates 0–6),
`docs/GO_LIVE_2026_10_31.md` (WS1–WS4 + Go/No-Go criteria),
`docs/REAL_MONEY_READINESS.md`, `docs/XRP_REAL_MONEY_STATUS_2026_10_10.md`,
`docs/FRONTEND_HEALTH_ISSUES.md`, `docs/THREAT_MODEL.md`.

**Nothing here authorises placing an order.** `LIVE_ALLOWED` stays false and
the standing gates stay where they are; this is the list of what has to be
true *first*.

---

## 1. Why we are late

Five reasons, each measured rather than inferred. The first two are the
schedule; the last three are what the time actually went into.

### 1.1 The critical path has been zero for most of the window

`docs/GO_LIVE_2026_10_31.md` (written 2026-10-10) measured the funnel as
**1,608 scans → 0 `execution_ready`**, of which 464 candidates were analysed
in cells that already pass the positive gate and still produced **0 ready**.
Week 1's stated target was "≥1 ready candidate/hour by Oct 17". That number
is the whole schedule: no gate downstream of it can be met by tuning, because
nothing reaches the order path.

Root causes found along the way, both real:

- Two gates starved XRP for the first eight days. The entry-side liquidation
  veto refused every 100× candidate when the 0.472% stop needs ≤68.59×, and
  the headless autopilot's `--require-positive` skipped **both XRP cells on
  80/80 of the last 80 evaluations** because `MEASURED_POSITIVE_CELLS`
  predated the XRP exports. Both fixed 2026-10-10 ~21:35; the first automated
  entry since 2026-10-02 fired that day at 14:47:47Z.
- What still refuses most ticks is the confidence floor (`conf<70` on
  915/1135 of that day's rejects) — the floor working, not a defect.

### 1.2 The strategies could not pay the fee wall

The measured result across the library: **all strategies −6.229R per trade**,
driven by an average fee toll of **6.556R**, because stops average far too
tight against a **0.472%** taker round trip. FVG is the best signal in the
library (47.3% wins, +0.419R gross) and loses 7.845R purely on geometry.
Thirteen strategies produce four that trade. That is why the funnel is empty
in the first place — the fee wall was never a reporting problem to fix, it is
a geometry problem, and geometry work is what the schedule did not budget.

### 1.3 Evidence accrual is uptime-bound, and the loop was starved

The learning store needs **200+ rows** and sat at **91** accruing ~12.5/week
on 2026-10-10 → the rows gate ETA was **~Dec 2026**, not October. Accrual only
happens while the app runs and is armed, and the app was not stable: the
watchdog log shows `relaunched (heartbeat stale)` five times on 2026-10-12,
and on 2026-10-13 it fires a `round catch-up` retry every ~5 minutes
(20:19 → 20:40, no completion marker, no running round). Uptime is the
#1 accrual lever by the plan's own audit, and it has not been steady.

### 1.4 A large share of elapsed time went into recovering correctness

Not optional work, but not gate progress either:

- `decision/decision_engine.py` corrupted **three times** by concurrent
  writes in one session, `indicators/numpy_engine.py` once — each could have
  shipped a wrong number.
- Hollow exports (a summary claiming trades with an empty ledger), phantom
  duplicate trades (53 twins from an INSERT-only `save()`), 707 fixture rows
  appended into the audit journal by pytest, quarantined `realised_fees` rows,
  and a runner that needed a whole verification tool added this session.
- Two CI gates were red and one still is: the dead-code audit failed on a
  newly-dead function (fixed 2026-10-13), the corpus-completeness audit exits 1
  on 10 problems, and the full pytest sweep returns **4 failed / 0 errors**
  (listed in `docs/OUTSTANDING_STATUS_2026_10_13.md`).
- This session spent a 20-minute engine slot to prove the export path on a
  30-day DOGE window, then had to restore the DOGE cell file because that
  proof run had re-baselined a live safety input.

### 1.5 The 8 October target was set ahead of the gates that must hold

The repo never had a plan that reached 8 October: `docs/GO_LIVE_2026_10_31.md`
exists because the realistic date moved, and even *that* plan says the
statistical proof ("≥80% OOS WR, ≥30 trades/setup, 200+ rows") **will not be
reached by Oct 31 at any plausible throughput** — 0 of 40 cells are at bar and
the best measured win rate is ~55%. October was only ever reachable via
path (B): an explicitly recorded operator exception to the 80% WR bar for a
micro-pilot. So "late" is partly a target set before its own gates, and
partly a critical path that had not moved.

Add the machine limit that no plan can wish away: **one backtest engine at a
time on a 4-core laptop**. A single 30-day leg takes ~20 minutes when starved
and the 97.9-day DOGE window did not run to completion in any attempt.

---

## 2. The requirement list, with status as measured 2026-10-13

Legend: **DONE** · **PARTIAL** · **OPEN** · **BLOCKED** (needs the operator or
the venue).

### Gate 0 — trustworthy baseline (before anything else)

| # | Requirement | Status |
| --- | --- | --- |
| 0.1 | Record git state, hashes and timestamps for the four in-scope `*_latest.json` exports, strategy config, execution policy, ledgers | PARTIAL — every export carries a dataset manifest + code fingerprint + registry entry; no single immutable bundle across the four cells |
| 0.2 | Read-only readiness reports: account mode, `LIVE_ALLOWED`, armed state, kill switch, open positions/orders, heartbeat | OPEN — needs the app/venue read |
| 0.3 | Resolve contradictory docs; mark each item built / measured / validated | PARTIAL — `docs/OUTSTANDING_STATUS_2026_10_13.md` now does this for the 15-item list; the four phase-status docs still disagree (see P0-3) |

### Gate 1 — account state and risk controls (P0)

| # | Requirement | Status |
| --- | --- | --- |
| 1.1 | Close-once by position identity; repeated close notifications spend **one** loss; two same-price trades stay two | **OPEN and currently failing** — `tests/test_paper_close_dedup.py::test_dedup_a_close_delivered_three_times_is_counted_once` asserts `_loss_streak == 0`, gets 1. Another agent holds `paper_trading/automation.py` (modified, untracked test file) |
| 1.2 | Consecutive-loss counter driven by production closes; daily drawdown, per-trade sizing, open-position and notional caps proven by negative tests | DONE — `tools/risk_gate_audit.py` exit 0 (every aggregate cap reachable, every venue path gated); safety contract suite green |
| 1.3 | Boot reconciliation cannot silently discard or orphan an open position | PARTIAL — reconciliation + quarantine tooling exists and is tested; not proven against a live venue restart |
| 1.4 | No stale testnet positions/orders (operator action) | BLOCKED — operator |
| 1.5 | Kill-switch drill (GUI hotkey + file) proves entries stop and outstanding orders are handled | PARTIAL — CI asserts nothing auto-clears the kill switch; the drill itself is a testnet action |
| 1.6 | Unhealthy/stale feed blocks new entries and recovers only when health returns | PARTIAL — feed-flap history persists across restart; drill not evidenced |

### Gate 2 — the XRP/DOGE order path (P0)

| # | Requirement | Status |
| --- | --- | --- |
| 2.1 | Live product specs for XRP and DOGE verified from the venue's **production** endpoint (product id, contract value, lot step/min, tick, fees, leverage, position limits) | OPEN — `docs/LIVE_XRPUSD_SPEC_CHECK_2026_10_11.md` exists; DOGE must not be inferred from XRP |
| 2.2 | Bracket-leg `product_id` propagation fixed and proven with an open testnet position; stop/target cannot invert from rounding | OPEN |
| 2.3 | Deadman/heartbeat endpoint confirmed, or the exchange-side gap documented with a compensating control | OPEN |
| 2.4 | Telemetry: decision→ack, decision→fill, tick→management, intended vs filled price, rejects/retries, realised fees | **PARTIAL — the weakest measured area.** Realised fees are measured (814 fills; 505 at exactly the modelled taker 0.059%, 5 maker fills at 0.0236%, 75 underivable with a reason). But `decision_to_fill_ms` is **null in 303 of 303** latency records and the newest record has every segment except guards/submit null; the 69 negative `ack_to_fill_ms` values are all pre-2026-10-04 history |
| 2.5 | Final-config testnet rehearsal per symbol: place → fill → bracket → manage → cancel → restart/reconcile, plus rejection tests (missing product id, invalid size, breached caps, stale feed, kill switch, duplicate close) | OPEN |

### Gate 3 — stable, reproducible cell evidence (the critical path)

| # | Requirement | Status |
| --- | --- | --- |
| 3.1 | Identical code/config/fees/window/schema across repeated runs; each archived with data hash, code fingerprint, mode, fees, timestamp; never overwrite the only baseline | PARTIAL — every export now carries dataset manifest + fingerprint + registry claim, and `tools/verify_run_export.py` checks an export against its own ledger. As of 2026-10-13 the **daily round requires the check**: a leg whose export contradicts itself refuses the round's completion marker instead of being recorded. Measured limit, same day: re-running XRP SWING 30d on the current tree reproduced **every decision field** on the 39 shared trades and **no money field** (expectancy 0.7561 -> 0.8515) because the candle window's hash moved while its length did not -- so cell numbers are comparable only across matching `candle_hash`. A proof run also still overwrote a cell baseline this session (fixed by restore) |
| 3.2 | Full funnel diagnosis for **XRP SWING and DOGE SWING**; fix the measured binding defect without lowering any floor | **MEASURED TODAY — the binding gate is now the VALID gate, not the downstream chain.** See §2a. DOGE SWING not yet run |
| 3.3 | ≥1 eligible cell produces `execution_ready` on **3 separate days** with a measurable steady rate | OPEN — this is the Go/No-Go criterion #1 |
| 3.4 | Per cell: current export, ≥30 (prefer 50+) closed trades, positive OOS expectancy, P(expectancy ≤ 0) ≤ 0.20, 80% OOS WR unless an operator exception is recorded, holding across ≥3 disjoint chronological windows | OPEN — 0 of 40 cells at bar; best WR ~55% |
| 3.5 | Reconcile DOGE's corpus signal with the engine path; if the sign flips across comparable runs, classify unstable and block DOGE | OPEN — and now measured a third time: DOGE SWING reads **−0.1459 over 30 days (0/3 OOS folds positive)** vs **+0.0721 over 140,976 candles** |
| 3.6 | Keep SCALP out of the allowlist until it passes statistical *and* fee-share gates | DONE at the gate level — XRP SCALP (fee share 134.6%) and DOGE SCALP (44.7% vs the 25% ceiling) are refused by the roster/allowlist |

### Gate 4 — endurance, observability, release quality

| # | Requirement | Status |
| --- | --- | --- |
| 4.1 | Paper/testnet endurance with strict allowlisting, ≤1 open position across the two correlated assets, limit-only where supported, smallest venue-valid size, all stops enforced | OPEN |
| 4.2 | Watchdog, uptime task, battery behaviour, stale-heartbeat restart and stop window verified in operation | **OPEN and currently not met** — five stale-heartbeat relaunches on 10-12; 5-minute `round catch-up` loop on 10-13 (`docs/FRONTEND_HEALTH_ISSUES.md` #6 open) |
| 4.3 | Reconcile every decision/order/fill/bracket/close across app journal, local store and venue; alert on stale heartbeat, unknown balance, missing venue order count, unpriced fill, unexpected fee, orphan exposure, quarantined row, ledger mismatch | PARTIAL — reconciliation tooling + quarantine exist; 9 `RECONCILE: unresolved` rows in `data/execution/maker_events.jsonl` are exactly this signal, unresolved |
| 4.4 | Headless contract tests (decision payload, `TerminalStateService`), plus lint/type/coverage gates; packaged-app smoke test; tests must not mutate production ledgers | PARTIAL — contract tests exist (13 in `test_decision_contract.py`), journal-hygiene gate exists, **no lint/type/coverage gate exists at all** |

### Gate 5 — written Go/No-Go (operator only)

- Pack contents: allowed cell(s), verified venue specs, seed, max lots/notional,
  1-position cap, per-trade and daily loss caps, consecutive-loss halt, session
  trade cap, order/exit policy, fee/slippage assumptions, uptime plan,
  kill-switch procedure, evidence and known limitations. **OPEN (operator)**
- Two paths: **strict** (no orders until 80% OOS WR + sample + expectancy + fee
  + safety + execution gates all pass) or a **recorded micro-pilot exception**.
  The exception must be written down at Go/No-Go, not assumed.
- `LIVE_ALLOWED` stays false until that signature. **Currently: `LIVE_ALLOWED=False`.**

### Gate 6 — advance or stop

- 2–4 weeks of micro-live *and* enough trades for a like-for-like comparison
  with paper; advancement only inside the pre-agreed paper tolerance (WR ±5
  points), no breaches, no auto-compounding. **OPEN (not started).**

### Non-negotiable positions (unchanged)

No lowered thresholds, no skipped OOS validation, no full-capital deployment,
no live orders without enforced risk gates, no GUI bypass of safety checks, no
unattended live automation without written approval. Maker fill rate is
**0.0%** with **0 fee saving banked** (`tools/maker_fill_report.py`: 2 rests,
1 resolved-by-disarm, 0 filled), and a modelled maker re-cost is not
maker-fill evidence. On a $0.40 wallet, $0.40 → $4 is +900% on an instrument
whose stop-out costs ≈46% of the wallet at max size — the docs' own words are
"a gamble ratio, not a plan".

---

## 2a. WS1 measurement, 2026-10-13: where the XRP funnel actually dies

Two read-only diagnoses on the **same** 20,000-candle XRPUSD 1m window
(≈14 days), stride 8, balance 0.40 — the live-analysis path the autopilot
uses, not the backtest engine:

`python -X utf8 -m tools.execution_ready_diagnosis --symbol XRPUSD --mode SWING --candles 20000 --stride 8 --balance 0.40`

```
2,488 ticks | no_valid_candidate 2,488 (100.0%) | execution_ready 0
verdicts: 2,458 NO TRADE, 30 WATCH
```

`python -X utf8 -m tools.valid_gate_diagnosis --symbol XRPUSD --mode SWING --candles 20000 --stride 8 --balance 0.40`

```
WHERE VALIDITY IS LOST (per strategy signal, 7,464 signals)
  strategy_no_setup   6,219  83.3%     <- the strategies simply do not fire
  regime_gate           923  12.4%
  confidence_floor       22   0.3%     <- the floor is NOT the problem
  valid_survived        300   4.0%

PER-STRATEGY       total   ran  surv  floor  regime
  Order Block       2488   913   146      0     767
  Momentum          2488   303   153     22     128
  Donchian Breakout 2488    29     1      0      28

TOP REASONS
  2249  Inside the Donchian channel
  1324  Order block already mitigated
   251  Weak Order Block
   149  XRP: only long side
  ~300  ATR below min - dead zone (clustered)
```

Three findings that change the plan:

1. **Confidence floors are not the blocker** (0.3%). The 10-10 note that
   pointed at `conf<70` was about the live loop's rejects; on this window the
   refusals are upstream of confidence, at setup and regime.
2. **Entry supply is thin by construction**: 83.3% of signals are
   `strategy_no_setup` — 2,249 "Inside the Donchian channel" and 1,324
   "Order block already mitigated" — plus ~300 ATR dead-zone refusals. Only
   4.0% of signals survive validity.
3. **The two tools disagree, and that is the top thing to fix next.**
   `valid_gate_diagnosis` counts **300 surviving signals**, while
   `execution_ready_diagnosis` sees **zero** ticks with a valid candidate on
   the same window. One counts per strategy signal, the other the candidate
   the decision engine ultimately selects; until that bridge is explained,
   "why is `execution_ready` zero" has two mutually inconsistent answers and
   neither can be trusted to drive a fix.

## 3. What is genuinely in good shape

Worth stating so the list is not read as a wall of red:

- The export pipeline: dataset manifest + candle hash + code fingerprint +
  experiment registry + bootstrap CI + p-values + DSR + sensitivity, checked
  by `tools/verify_run_export.py` (55/55 on the DOGE 30d run, 42/42 without the
  log), guarded by tests -- and since 2026-10-13 **required by the round
  runner**: a leg whose export fails self-consistency withholds the round's
  completion marker instead of being recorded. The 55/55 figure is at
  `f54c9a43`; re-checked at `bbab5826` that same file reports 2
  revision-drift failures and 0 self-contradictions.
- The risk gate: aggregate caps reachable, every order path gated, kill switch
  intact, dead-code and journal-hygiene gates in CI.
- Realised fees measured per fill from the venue, with the modelled-vs-realised
  comparison recorded and underivable values left as `None` + reason.
- The engine: deterministic, ~10× faster than the contended leg, and it says
  `STARVED` in its own log instead of silently producing a skewed number.

## 4. The critical path, in one line

**Get a candidate to `execution_ready` on three separate days, without
lowering a floor — everything else on this list is either already done or is
gated behind that number.**

As measured today, that means two concrete jobs, in this order:

1. Reconcile the 300-vs-0 discrepancy in §2a, so the binding constraint is a
   single agreed number rather than two.
2. Then attack whatever that number points at — today's evidence says
   `strategy_no_setup` (83.3%) and the regime gate (12.4%), i.e. entry supply
   and regime admission, **not** the confidence floor and not the fee wall.

Both are read-only measurements plus a fix; neither lowers a gate.
