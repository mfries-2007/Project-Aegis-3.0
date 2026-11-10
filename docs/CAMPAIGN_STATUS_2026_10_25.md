# Campaign status — ETH / DOGE / XRP loops, live gate, re-open rules**Written 2026-10-25; updated 2026-10-26 with the XRP holdout
result, and again on 2026-10-26 evening with both repair rounds
(DOGE D8, ETH D15) run and frozen and their forward windows
registered.** One document for the standing question: where
 does each funding symbol stand, what would live activation require, and
what evidence would a future re-open of any cell need. Every number
below is from a recorded run log or a pre-registered walk; no bar has
been lowered anywhere in this campaign.

---

## 0. STANDING OPERATOR DECISIONS

**2026-10-26 — frequency benchmark ON HOLD.** The 2.0-trade/day
floor (bar 4, and ETH's 1.0–3.0/day band) is **suspended campaign-wide
and is not scored anywhere** until the operator reinstates it. Every
other bar stays exactly where it was — nothing else was waived. The
operator's directive: every remaining failing bar must be repaired and
retested under the same procedure (pre-registered hypothesis, one knob
at a time, dev/holdout separation, no bar lowered) **until the cells
are perfect and up to mark**.

Current failing-bar inventory with freq on hold:

| Cell | Failing bars (freq waived) | State |
|---|---|---|
| XRP SWING | **none** — holdout passed all scored bars 2026-10-26 | **step 8 RESTARTED 2026-10-27T00:22:53Z after the parity repair**: the frozen conf≥80 gate was backtest-only; operator approved the live-path fix, it is implemented + tested (see the XRP procedure STEP 8 section). Paper rows from 22:09 IST 2026-10-26 to the restart are UNSCORED; the 30-outcome clock starts at the restart. **Day-1 review 2026-10-27: 0/30 outcomes; seven-row table has no observable row yet (row 5 vacuous, row 6 not checkable — signal ts is wall-clock). ONE stop-class mismatch found and fixed same day: the admission gate never reached an execution-ready entry, so DOGE conf 84 opened under floor 85 (that trade is UNSCORED; XRP's clock unchanged).** |
| DOGE SWING | **none on dev** — repair round D8 (conf≥85) held every registered band on 2026-10-26: netR +0.7732, PF 2.3061, share 6.9%, P 0.0282, DD 6.0%, n=23 (freq 0.27/day observed, not scored) | **FROZEN**; the spent holdout can never score it → fresh forward window registered 2026-10-26 (boundary 16:00 UTC), evidence channel running |
| ETH SWING | **none on dev** — repair round D15 (session allowlist) held every registered band on 2026-10-26: netR +0.3758, PF 1.3428, share 20.6%, P 0.1428, DD 9.7%, n=71 (freq 0.83/day observed, not scored) | **FROZEN**; Phase H evidence channel amended D14→D15 while still empty (boundary and ≥30 rule unmoved), channel running |

**Both repair loops were run and scored 2026-10-26** under the same
procedure (offline transfer diagnosis → registered bands → one knob →
rule (a)/(b)/(c) as written). Every bar that carried each cell's
holdout failure improved under a single admission change; no bar was
lowered anywhere. The dev-pass is **development, not evidence** —
validation for both cells is the fresh forward window, per the
re-open rule.

---

---

## 1. Cell outcomes

| Cell | Dev loop | One-shot holdout | Status |
|---|---|---|---|
| **ETH SWING** | D0→D14, **7/7 bars PASS** frozen at D14 (PF 1.2559, fee share 24.7%, freq 1.12/day, DD 18.3%); **repair D15 (2026-10-26): all bands held, frozen** | **MISSED** — in-sample PF 1.057 vs OOS PF 0.499, WR 14.6% (n=48); "in-sample edge did not survive" | **NOT READY** — tail spent; repaired candidate frozen and now accruing fresh forward evidence (Phase H) |
| **DOGE SWING** | D0→D7 + ceiling analysis; **5/6 bars** at D6 (netR +0.3033, PF 1.34, share 20.3%, DD 14.8%) under your granted frequency exception (0.84/day); **repair D8 (2026-10-26): all six bands held, frozen** | **MISSED** — netR −0.0366, PF 0.949, WR 29.3%; only DD passed | **NOT READY** — tail spent; repaired candidate frozen and now accruing fresh forward evidence |
| **XRP SWING** | D0→D8, **5/6 bars PASS** frozen at D8 (netR +0.1880, PF 1.2697, share 19.5%, P 0.1902, DD 5.1%; freq 0.74/day the sole miss) under your granted frequency exception (2026-10-25 23:50) | **PASSED** — 2026-10-26 00:03: 4/4 scored bars, netR +0.8055, P 0.0047, PF 2.5932, share 6.1%, DD 1.8%, CI lower +0.039; freq 0.81/day observed under the exception; tail now spent | **HOLDOUT PASS under freq exception — paper-trade (step 8) gates live use** |

### XRP — what the resumed loop measured (D5, D6)

Both remaining geometry axes were attacked and **both refuted
pre-run** by candle-tape walks validated to reproduce D4's actual
ledger within 0.002 on every bar:

- **D5, TP 2.5R→3.0R**: expectancy turns **negative** (−0.013R, PF 0.98);
  share explodes to 158% (gross collapses before fees do).
- **D6, stop 2.0×ATR→2.5×ATR**: expectancy **zero** (+0.0005R, PF 0.99);
  at 3.0× negative (−0.095R). TP scales with the stop, so wider
  geometry demands more travel both ways inside multi-hour holds than
  XRP's distribution pays.

Consequence: the 2.5R / 2.0×ATR15m geometry sits at a local optimum
for this cell, measured from **both axes**. Combined with all-maker
legs (already in D4), the fee-share bar (25%) sits at 30.2% and cannot
be moved by fees or geometry — three independent measurements. The
frequency lever was then measured offline (D7, `tools/xrp_chain_diag.py`):
the conf≥80 supply is blocked **solely** by the triple-AND confirmation,
and even granting every relaxation ETH itself refuted lands the cell at
~0.95–1.1/day — **freq ≥ 2.0/day is structurally unreachable, measured
from six independent directions**; share ≤25% is structural by three.

### XRP — how the loop finished (D8 → holdout)

- **D8 (the last unmeasured lever):** one env change,
  `AEGIS_SESSION_ALLOWLIST` excluding ASIA (00–07 UTC). Result **5/6,
  exactly as registered** — share 30.2%→19.5% PASS, P→0.1902 PASS
  (first round ever to clear both), netR +0.1880, PF 1.2697, DD 5.1%;
  freq 0.74/day the sole FAIL (ASIA gating removes a third of the
  sample by construction).
- **Your decision (2026-10-25 23:50):** freq exception granted — bar 4
  only, waived for the holdout run; bars 1/2/3/5 and the overtrade
  ceiling stay in force.
- **One-shot holdout (2026-10-26 00:03):** 57,210 candles / 39.7 days,
  frozen D8, dev slice never loaded. **PASS on every scored bar** —
  +0.8055R, P 0.0047, PF 2.5932, share 6.1%, DD 1.8%, CI lower +0.039,
  n=32 (registered expectation 29–30), rolling-8h 3 (no void). Transfer
  was favorable in every dimension; recorded with the standing caveat
  that one 39.7-day tail at n=32 is one sample of one regime.
- **Tail is now spent permanently; no tuning follows.** Next required
  step is paper-trade of the frozen D8 candidate (step 8) — live
  signals, prices, sizing, costs, exits measured against these
  assumptions; any mismatch = STOP, never increase size.

### SCALP triage — is a SCALP loop worth an engine round? **No.**

Measured evidence already on disk (five-cell matrix + fee-filter
synthesis, 2026-10-24):

- **XRP SCALP**: fee share **>100%** (worst cell in the matrix). The
  mild admission lever — drop the top-25% feeR trades — leaves PF
  **0.758**, expectancy **−0.227R**. No recovery path by filtering.
- **DOGE SCALP**: fee share **44.7%** vs the 25% ceiling; top-25%
  feeR filter → PF 1.114 but share still **60.7%**; top-50% → PF 0.754
  (negative). Fee stress L8 = 0.9158 FAIL; it crosses PF 1.00 only
  after a 28% fee cut.
- SCALP's 5m/0.11–0.15% stop geometry pays the round trip out of a
  stop that is barely larger than the fee itself — the cost gate fails
  by construction before any signal quality is considered.

**Verdict: both SCALP cells stay excluded.** A scalp loop would spend
engine rounds re-measuring a documented failure. The only admissible
precondition for ever opening one: paper-measured maker-fill evidence
that the real round trip is materially below the taker schedule — a
measurement, not a tuning loop.

---

## 2. The live-activation gate (2026-10-27 re-read: key 1 open, 4/6 criteria evidenced)

- **Key 1 has been OPEN since the operator override: `LIVE_ALLOWED=True`
  (`config/exec_policy.py`, 2026-10-18, amended 2026-10-20).** The
  companion keys are still closed: `AEGIS_LIVE_CONFIRM=I_UNDERSTAND`
  is in no launch path, and `arm()` runs only from an explicit action;
  the launch paths do carry `AEGIS_EXEC_ARMED=1`. Activation therefore
  still fails closed and cannot be bypassed by a file (by design,
  recorded 2026-10-15).
- **GO_LIVE 2026-10-31 Go/No-Go criteria — re-read 2026-10-27:
  4/6 evidenced, 2/6 are operator actions.** (1) execution_ready on
  ≥3 separate days — **MET** (XRP 4 days, recorded 2026-10-18 in
  docs/WORK_PROGRESS_TRACKER.md); (2) final-config testnet rehearsal —
  **PASS 11/11, 2026-10-18** (place→bracket→manage→cancel, deadman,
  risk-gate refusals exercised); (3) live product-ID verification +
  latency probe — **DONE, re-run 2026-10-18, 6/6 ids match prod**;
  (4) kill-switch drill + 3-loss stop + daily cap — **PASS 2026-10-16,
  14 checks, venue-confirmed** (docs/KILL_SWITCH_DRILL_2026_10_16.md),
  with criterion 4's "confirmed by the operator" half outstanding;
  (5) **operator signature** — (a) approve going live before the 80%
  WR gate, (b) automation vs manual-confirm, (c) seed USD amount:
  **OPEN, these three answers are the whole remaining gate**;
  (6) honest WS2 evidence report — **this document plus the per-cell
  procedure docs.** Note the live *scope* (`execution/live_scope.py`)
  still permits only DOGEUSD/ETHUSD with Order Block as the opening
  strategy — the three frozen SWING cells are NOT in the live-opening
  scope yet; widening it is an operator decision recorded in policy,
  not a code gap.
- **2026-10-27 — three symbols now scan SIDE BY SIDE under their own
  registered configs.** The paper launch paths (uptime_start.bat,
  watchdog.ps1) focus XRPUSD+DOGEUSD+ETHUSD, pin the rotation to
  SWING, and carry per-symbol overrides (confidence floor, session
  allowlist, risk cap) via `config/symbol_env.py`; the process
  globals remain byte-identical to XRP's frozen D8 values.
  Max-leverage mode (`AEGIS_LEVERAGE_AT_MAX=1`) takes each symbol's
  official venue cap — **ETH 200x, DOGE 100x, XRP 100x**, from the
  contract guides AND the live products endpoint's initial_margin
  (verified 2026-10-27; a DOGE→50x support notice is not yet live
  endpoint behaviour) — while the liquidation ceiling clamp still
  bounds leverage by stop geometry.
- Standing P0 items from your readiness procedure remain open:
  ledger reconciliation of ambiguous rows, loss-streak persistence
  across restart, feed-failure guard proof.
- **Deviation in force:** 100× leverage cap (signed 2026-10-18) —
  recorded as a *margin-affordability* ceiling, not a size multiplier;
  sizing stays risk-based. Any live phase still obeys 1 position,
  2%/trade, 5% daily cap, 3-loss stop, manual confirm per order.
- **FOUND 2026-10-26 (step 8's first investigation) and REPAIRED
  2026-10-27: the confidence admission gate was BACKTEST-ONLY.**
  `AEGIS_MIN_ENTRY_CONFIDENCE` was consumed solely by
  `backtesting/backtest_engine.py` (its open loop, funnel counter
  `open_refused_low_confidence`); the live/paper path resolved floors
  from `config/strategy_config.py` instead (XRPUSD: 50/60/75 —
  DOGEUSD: 70/75 — ETHUSD: 62-80), so a paper/live order could open
  a candidate the frozen backtest refused before sizing. Session
  allowlist and risk cap were always shared by both paths.
  **Repair (operator-approved option (a)): the engine's exact
  semantics were mirrored onto the live seam**
  (`decision/automation_payload.py`, the module every automation
  consumer reads and the one `backtesting/**` does NOT import), the
  scanner's reject row now names the refusal (`admission<80`), and
  five new tests pin both halves — 10/10 + 87/87 tests, syntax clean,
  backtests unchanged by construction (no engine import) and by
  re-run (XRP D8 harness, bar-for-bar vs its registered row). A
  concurrent-pass guard was added to the accrual runner the same
  night. It never affected the ETH/DOGE forward windows, which are
  engine replays where the gate was always enforced — it blocks each
  cell's PAPER step, and XRP's step-8 clock now restarts on the
  repaired pipeline.

**ETH and DOGE have no positive out-of-sample evidence (both tails
spent on a miss); their REPAIRED candidates are now frozen and
accruing fresh forward evidence that can produce some. XRP has a
holdout PASS under your written freq exception — it is the only cell
in front of the paper-trade step; live activation still needs the
gate section closed in full.**

---

## 3. What a future re-open must show (per cell)

The bar set never moved; a re-open restarts the clock, not the rules.

| Cell | Fresh data required | Evidence to clear |
|---|---|---|
| **ETH** | **Window registered and running.** Boundary **LOCKED at 2026-10-25T17:00 UTC** (Phase H); evidence channel = forward paper-logging of the **frozen D15 config** (amended from D14 on 2026-10-26 while the channel was still empty, exactly as D15's rule (a) authorised — verified: no forward row existed). The spent holdout can never be reused. | The same seven bars on the new window; ≥30 closed outcomes minimum before any one-shot verdict; transfer demonstrated (the failure mode that killed it was IS→OOS non-transfer). Runner: `python -X utf8 -m tools.forward_accrual --cell eth`. |
| **DOGE** | **Window registered and running.** Boundary **LOCKED at 2026-10-26T16:00 UTC** (registered 15:45 UTC, i.e. before any candle in it closed); evidence channel = forward paper-logging of the **frozen D8 config** (D6 env + conf≥85). The freq exception you granted stands only for the dev record; this window re-registers its own rules (freq on hold per §0). | The five scored bars — this time *transfer* is the question, not dev quality: D8's bands were designed off BOTH windows' arithmetic (the 80-84 tier was the transfer-fragile population, measured in dev and holdout). n≥30 before any verdict. Runner: `python -X utf8 -m tools.forward_accrual --cell doge`. |
| **XRP** | **Tail spent (holdout passed 2026-10-26).** The immediate currency is the **step-8 paper-trade protocol registered 2026-10-26** (seven assumption→observation rows, daily review, ≥30 closed paper outcomes before any go/no-go); behind it, forward paper-logged signals on the frozen D8 config — same channel as ETH/DOGE. | The five scored bars (freq on hold per §0) on a fresh window; n≥30 before any verdict. Transfer must be shown again — the holdout pass is one 39.7-day regime sample. Step 8 must show the LIVE PIPELINE reproducing the backtest's fills, sizing, costs and exits before any size is discussed. |

**Universal conditions** (your standing procedure): pre-registered
rules before every run, one change at a time, dev/holdout separation,
no bar lowered to produce a pass, paper-trade before any live size,
and a "not ready" decision is a valid outcome — all six already
honored across the three loops.

---

## 4. The funding arithmetic (unchanged since 2026-10-14)

Wallet $0.80; ladder $20→$227 by 2027-05-27 needs +69.8%/month from
rung 1. Best measured cell point estimate ≈ +8.6%/month with a CI
including zero — the ladder is not reachable by compounding $0.80;
the funding plan's own conclusion stands: **deposits buy the rungs,
the account's job is to not lose them and add a measured increment**
($129 deposit → +8%/month reaches $227). Volatility of the current
market is worth more as **fresh out-of-sample data** than as a bet —
which is exactly what section 3's forward paper logging collects at
zero risk.
