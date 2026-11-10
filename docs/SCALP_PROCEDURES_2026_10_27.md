# SCALP PROCEDURES — DOGE / ETH / XRP (registered 2026-10-27, before any round)

**Operator directive (2026-10-27):** *"all like for doge eth and xrp both
modes whichever are remaining"* — run the same eight-step procedure on
every cell the campaign has not yet looped. The three SWING cells are not
available: XRP SWING is at step 8 (paper, 0/30) and DOGE/ETH SWING have
spent holdouts that may re-open **only** on fresh forward data (their own
procedures' FRESH-DATA rule). What remains untouched are the three SCALP
cells, registered here **before any round**, one cell at a time in the
order DOGE → ETH → XRP.

Shared harness: `python -X utf8 -m tools.scalp_dev_harness {doge|eth|xrp}` —
it loads the dev slice only, prints the pre-registered bars, checkpoints
raw numbers before any metrics code runs, and never loads the holdout.

---

## §0 Standing operator decisions that apply to all three cells

- **Frequency benchmark 2.0/day is ON HOLD** (2026-10-25 23:50, held
  again 2026-10-27). The harness **prints** freq and marks it
  `UNSCORED`; it never contributes to a verdict. Every other bar is
  scored exactly as written. Re-enabling it is an operator act, not a
  tuning act.
- Sample adequacy is a scored gate, not a formality: **n ≥ 50** scores
  every bar without caveat; **n 20–49** scores with a registered
  thin-sample caveat; **n < 20** is a BASELINE with no verdict.
- No bar may be lowered after a run. A FAIL is reported with both
  numbers; the operator may grant an explicit exception, recorded here
  before any holdout (the DOGE/XRP freq precedent).

---

## §1 Test conditions (fixed before anything runs)

| | DOGE SCALP | ETH SCALP | XRP SCALP |
|---|---|---|---|
| Market / instrument | DOGEUSD perp | ETHUSD perp | XRPUSD perp |
| Timeframe | 1m entry chart (engine aggregates 5m/15m) | same | same |
| Strategy type | mean-reversion / breakout roster already in `config/strategy_config.py` (Order Block, FVG, Squeeze, MACD) | same | same |
| Session | **engine default at D0** — no session gate; a session lever is only added by a registered round (precedent: XRP D8, ETH D15) | same | same |
| Capital | **$25** (launcher-registered) | **$50** | **$100** |
| Max loss / trade | engine risk map at D0 (legacy ~1–2% of balance); any cap via `AEGIS_MAX_RISK_PER_TRADE` only after registration | same | same |
| Max loss / day | **5% daily drawdown** (engine default, `AEGIS_DAILY_LOSS_CAP=0.05`), blocks opens until the next UTC day | same | same |
| Fees | taker **0.000590** / maker **0.000236** GST-inclusive (`config/instruments.py`); D0 runs **taker/taker legacy** | same | same |
| Slippage / spread | engine's candle-spread fill model (unchanged code) | same | same |
| Funding | engine applies and reports `funding_interval_hours` / `funding_paid` per trade | same | same |
| Fills | D0 = taker entry, taker exits. Passive legs (`entry=rest`, p=1.0, TP maker, SL maker) only after a registered round — DOGE/XRP SWING D2/D6 are the precedent | same | same |
| Leverage | venue caps **ETH 200x / DOGE 100x / XRP 100x** (official guides + live products endpoint, re-verified 2026-10-27). D0 uses the engine's own ladder; `AEGIS_LEVERAGE_AT_MAX` is a launch-path setting, not a backtest input | same | same |

**No leverage manufactured PnL.** R-based bars (expectancy, P(exp≤0), PF,
landmine) are invariant to size, so leverage cannot move them; the
%-bars (DD, fee share, PnL%) are computed against the registered capital
above, not against a levered balance. This is recorded here so a later
round cannot quietly scale size to pass a %-bar.

## §1a Capital — OPERATIVE condition (operator, 2026-10-27): **$2.80**

The operator's ceiling is **$0.80 already approved + $2.00 maximum
further deposit = $2.80**, so $2.80 is the balance every bar in §5 is
judged against. The launcher capitals in §1 stay as the **edge
reference** (does the strategy have an edge at a normal stake?) — they
are not the go-live stake. Measured with the real sizing engine
(`decision/risk/position_size.py`, venue max leverage, the registered
per-cell risk caps) on each cell's own median geometry:

| cell | risk in force (measured) | qty at $2.80 | lots | opens? | balance for 1 lot | 1-lot risk | of that cell's own trades, % that size >=1 lot at $2.80 |
|---|---|---|---|---|---|---|---|
| **XRP SCALP** | 0.50% (XRP cap) | 1.00 | **1** | **YES** | **$1.41** | $0.0070 (0.25% of balance) | **92.9% (195/210)** |
| **XRP SWING** (frozen D8) | 0.50% (registered 0.005) | 0.00 at median stop (1.35%) | **0** | **only the tight-stop subset** | **$3.19** | $0.0159 (0.57%) | **44.1% (30/68)** |
| DOGE SCALP | 0.84% (legacy, no cap) | 0.00 | 0 | **NO at the registered cap** | **$7.96** | **$0.0674 = 1 lot (2.41% of balance)** | 0% (0/148) |
| DOGE SWING (frozen D8) | 0.87% (legacy, no cap) | 0.00 | 0 | NO at the registered cap | **$9.08** | **$0.0861 = 1 lot (3.08% of balance)** | 0% (0/23) |
| ETH SCALP | 0.40% (ETH cap) | 0.00 | 0 | **NO — impossible at any leverage** | **$52.93** | **$2.65 = 1 lot (94.7% of balance)** | 0% (0/6) |
| ETH SWING (frozen D15) | 0.40% (registered 0.004) | 0.00 | 0 | NO — impossible at any leverage | **$50.59** | **$2.22 = 1 lot (79.4% of balance)** | 0% (0/71) |

**CORRECTION 2, 2026-10-28:** the `1-lot risk` column above was
originally filled with the PER-UNIT stop (0.000668 / 0.000794 DOGE,
$21.17 / $20.24 ETH) instead of the risk of one whole lot. One lot is
100 DOGE and 0.01 ETH (`config/instruments.py`), so the real figures are
$0.0674 / $0.0861 for DOGE and $2.65 / $2.22 for ETH. The per-unit
ETH numbers implied "756% of the balance", which is a units artefact,
not a measurement.

**CORRECTION 2026-10-28 (recorded, not fitted):** the first version of
this table claimed XRP SWING opens 1 lot at $2.80 (breakeven $1.41) and
put DOGE at $6.53 / ETH at $61.09. Re-measured on 2026-10-28 with the
same engine (`PositionSize.calculate`, venue max leverage, margin cap
25%), live marks XRP 1.3272 / ETH 2353.99 / DOGE 0.079815, each cell's
**registered** risk (XRP 0.005, ETH 0.004, DOGE uncapped legacy) and
each cell's own **median stop from its last checkpoint ledger**:
XRP SWING's median stop is 1.35% of price (not the 0.53% implied by the
$1.41 figure), so its breakeven is **$3.19 and the median-size setup
sizes to 0 lots**; DOGE/ETH breakevens move with the ledger and price.
The direction of every conclusion survives except XRP SWING's
"opens at $2.80": only **XRP SCALP** sizes to 1 lot unconditionally;
XRP SWING opens on its **tighter-stop 44% subset**. Both numbers are
kept here so the earlier figure cannot be quoted again without this
row beside it.

Consequences registered NOW, before any round:

1. **At $2.80 only XRP can open a position.** XRP SCALP sizes to
   **1 lot** unconditionally (93% of its own setups); the frozen XRP
   **SWING** cell — the one live scope permits — opens only where its
   stop is at or tighter than 1.06% of price (44% of its own
   historical setups). 1 lot = `LIVE_MAX_OPEN_LOTS = 1` and the manual
   ticket's exactly-one-lot rule, so capital and live cap agree.
2. **At the registered caps, DOGE and ETH size to zero lots — but they
   are not the same impossibility.** DOGE would open 1 lot at $2.80 if
   a registered round raised the per-trade risk cap to >= 2.41%
   (SCALP) / >= 3.08% (SWING); that is an operator risk decision, and
   §1a.1 below proves the arithmetic. ETH cannot open at this capital
   at ANY leverage (one lot's stop is 79-95% of the account) — it needs
   ~$51. Until either happens both loops continue as **edge reference
   only**.
3. The go-live stake for XRP is **1 lot ≈ $1.33 notional, $0.0070
   risk per trade at SCALP's stop, $0.0159 at SWING's median stop
   (0.25-0.57% of the account)** — that IS the micro-pilot, sized by
   the same code that will size it live.
4. Runs at the operative capital use
   `AEGIS_DEV_BALANCE=2.80 python -X utf8 -m tools.scalp_dev_harness <cell>`.

### §1a.1 Leverage and tradeability — proved, not asserted (2026-10-28)

The operator's question: with the venue's own leverage (XRP/DOGE 100x,
ETH 200x, re-verified from the live products endpoint 2026-10-27), can
DOGE or ETH trade at $2.80? Leverage sets MARGIN, not RISK. The sizing
engine's two constraints are independent:

- **margin** `= notional / leverage <= 0.25 x balance`
- **risk**  `= quantity x stop_distance <= risk_percent x balance`

Measured at live prices with each cell's median stop:

| cell | 1 lot notional | margin @ venue max | risk budget at $2.80 (registered cap) | qty the risk budget buys |
|---|---|---|---|---|
| DOGE SCALP | $7.98 (100 DOGE) | **$0.080** (100x) | $0.0235 (0.84%) | 35 DOGE = 0.35 lot -> floors to 0 |
| DOGE SWING | $7.98 | **$0.080** (100x) | $0.0245 (0.87%) | 0.28 lot -> floors to 0 |
| ETH SCALP | $23.54 (0.01 ETH) | **$0.118** (200x) | $0.0112 (0.40%) | 0.00053 ETH -> floors to 0 |
| ETH SWING | $23.54 | **$0.118** (200x) | $0.0112 (0.40%) | 0.00053 ETH -> floors to 0 |

**Findings, each arithmetic and checkable:**

1. **Margin is never the binding constraint.** At venue-max leverage a
   whole lot costs $0.08 (DOGE) / $0.12 (ETH) of margin against $0.70
   available (25% of $2.80). Leverage already does everything leverage
   can do.
2. **DOGE becomes tradeable at $2.80 — but only by raising the risk
   cap, not the leverage.** One DOGE lot's stop is worth $0.0674
   (SCALP) / $0.0861 (SWING) = **2.41% / 3.08% of the account**. At the
   registered legacy risk (~0.84%) the budget buys 0.35 lot and floors
   to zero; at a risk cap of **>= 2.41% (SCALP) / >= 3.08% (SWING)**
   the engine returns exactly 1 lot. That is a real, sized trade — and
   it is also a real 2.4-3.1% single-stop loss against a 5% daily cap,
   i.e. two consecutive stop-outs reach the daily stop. Registering
   that cap is a **registered round with a prediction band**, not a
   config edit.
3. **ETH is provably impossible at $2.80 at ANY leverage, including
   200x.** One ETH lot's stop is $2.22-2.65 — the risk budget needed
   is 79-95% of the whole account per trade (and the risk-based
   breakeven is $50.59-52.93). Even at risk_percent = 100% (stake the
   entire account on one stop) the engine returns 0.13 of a lot. No
   leverage setting changes `quantity = risk_budget / stop_distance`,
   so ETH needs **~$51 of balance**, not leverage.
4. Therefore the earlier blanket claim "DOGE and ETH are structurally
   untradeable" is **half wrong**: DOGE is a risk-cap decision the
   operator can register; ETH is a capital decision only.

## §2 Data and split (locked now)

- Archive: 1m candles for all three symbols, span **2026-06-22 →
  today** (continuous; `CandleService.load` is the single loader every
  harness and the live scanner share).
- **Boundary: 2026-09-16 UTC — the same convention the three SWING
  procedures locked.** DOGE and ETH: **dev 123,131 / 123,142 candles =
  85.5 days**, **holdout 60,043 / 60,045 candles = 41.7 days**.
- XRP's candle set is assembled by the loader rather than a single
  recent file; D0 prints the actual dev/holdout counts and those
  printed counts **become the registered split** if they differ from the
  pattern above. The boundary itself does not move.
- The boundary may never be moved to fit a result, and candles before
  it may never enter a holdout score.

## §3 Check the data and reproduce first (D0, before any hypothesis)

D0 runs **unchanged engine code, no env**. Its job is threefold:

1. **Sanity** — candle count, span, missing-timestamp handling, and the
   funnel print. A gap or a short window is reported, not silently
   accepted.
2. **No lookahead** — decisions are taken at candle close on the same
   `AnalysisService` path the live scanner uses; the SWING loops'
   determinism gates (identical n/metrics across re-runs) are the
   standing evidence and are re-checked whenever a bar lands outside its
   band.
3. **Reproduce the current result** — compare D0's expectancy / PF /
   fee share / DD against `data/backtests/<SYM>_SCALP_latest.json`.
   Where the published file is a **30-day slice** (XRP's launcher slices
   the last 30 days) the windows differ by construction: that mismatch
   is **named in the D0 row**, and D0's own numbers become the registered
   baseline for this loop. If DOGE or ETH do not reproduce, the loop
   STOPS at D0 and the data/code drift is explained before any change.

## §4 Testable hypothesis, one change at a time

Every round registers, **before it runs**: the market condition claimed,
the exact entry/exit/invalidation, the one knob, the env line (if any),
a pre-registered prediction band for every bar, and decision rules for
"inside band" / "outside band" / "n moved". Change settings only for a
stated mechanism — never until the chart looks good. Two rounds that
changed two things are two wasted rounds.

## §5 Pre-registered bars (identical wording to the SWING procedures)

A candidate passes the DEV window only if **all** hold:

| # | Bar |
|---|---|
| 1 | net expectancy after costs **> 0** (pnl/risk per completed trade) **and** P(exp≤0) **≤ 0.20** (bootstrap, seed 0) |
| 2 | profit factor **≥ 1.15** |
| 3 | fee share **≤ 25%** (fees / gross move) |
| 4 | frequency **≥ 2.0/day** — **PRINTED, NOT SCORED** (§0) |
| 5 | max drawdown **≤ 20%** of registered capital, **and** landmine score ≥ −0.15R with n ≥ 20 |
| 6 | cost robustness via `tools.stress_42` on the export |

Plus the void rule: **rolling-8h open count > 12 voids the run regardless
of every other bar.** Whole-outcome reporting is mandatory each round:
win rate, average win and loss, net expectancy after costs, uncertainty,
PF, drawdown, losing streak, and a no-trade/simple benchmark comparison
where the launcher provides one — a high win rate alone is never a pass.

## §6 Development / holdout separation

Dev only is loaded during the loop. When **every** scored bar passes (or
the operator has granted a written exception for a named bar), the
candidate is **frozen**: env + config captured in the round row, then
**ONE pre-registered one-shot on the untouched holdout**, with pass/fail
rules written before the run. If the holdout result is used to change
the strategy, the holdout is **burned** and the cell needs new unseen
data (ETH/DOGE both know this cost first-hand).

## §7 Paper-trade the frozen candidate

Mirror of XRP's seven-row protocol (`docs/XRP_SWING_PROCEDURE_2026_10_25.md`
STEP 8): rest fills, exit costs, realized fees, realized risk fraction,
session gate, signal timing vs candle stamps, concurrency/cap — reviewed
daily, **≥ 30 closed paper outcomes** before any verdict. The admission
gate now reaches the ready path (`paper_trading/automation.py`, fixed
2026-10-27), so the frozen floor applies to paper entries too; any
mismatch is STOP-and-investigate, never a size increase.

## §8 Decision, including "not ready"

A cell that misses its pre-agreed bars, or whose evidence is too thin,
is recorded **NOT READY** and kept out of live trading. "Not ready" is a
valid outcome of this procedure, not a failure of it — all three SWING
cells have used it honestly, and the campaign's credibility rests on it.

---

## Round log — DOGE SCALP

| Round | Date | Registered change / hypothesis | Registered prediction | Result |
|---|---|---|---|---|
| **D0** | 2026-10-27 | **Reproduce only.** Unchanged engine code, no env: dev slice before 2026-09-16, capital $25, taker/taker, engine risk map, 5% daily cap, 2 slots. Establishes n, freq, expectancy, PF, fee share, DD, funnel — the baseline every later round's arithmetic builds on. | No numeric claim (baseline). Bookkeeping: n ≥ 20 or the cell is BASELINE ONLY; rolling-8h ≤ 12 or VOID; if the funnel shows a gate already firing at legacy, name it — that is the first hypothesis candidate. | **FAIL** — n=148 (full sample), 1.73/day, win 32.4%, net **+0.1071R** (+0.2568 gross), PF **1.0647**, fee share **75.8%**, DD **27.1%**, P(exp<=0)=**0.3723**, 95% CI lower -0.0501, avg win/loss +2.875R/-1.000R, max loss streak **22**, rolling-8h 11 (ok, void>12). PASS: expectancy>0, landmine. FAIL: P, PF, fee-share, DD. Freq held (unscored). Funnel: candidate_invalid 119351 / strategy_fired 37268 / **gate_strategy_invalid_late 84987** / **leverage_clamped_to_ceiling 34446** / open_refused_daily_cap 29. First hypothesis candidates per contract: late strategy invalidation (84987) + fee share (75.8%). Log: `data/reports/doge_scalp_dev_D0_2026_10_27.log`. |
| **D1** | 2026-10-29 | **Fee-share lever — ONE knob, the XRP SCALP D1 / SWING D2-D6 precedent: passive/maker execution legs.** env = `AEGIS_BACKTEST_ENTRY_LEG=rest`, `AEGIS_MAKER_FILL_PROBABILITY=1.0`, `AEGIS_TP_EXIT_LEG=maker`, `AEGIS_SL_EXIT_LEG=maker`; everything else unchanged (capital $25, no risk cap, no conf gate, 2 slots, 5% daily cap, legacy risk map). Fill model: p=1.0 rest holds the FILL SET identical to D0 and moves only fee RATES — 0.000590 taker -> 0.000236 maker on every leg = every fee exactly x0.4. | **PRE-REGISTERED 2026-10-29, computed off D0's checkpoint BEFORE launch** (`data/reports/d1_doge_scalp_maker_counterfactual.py` -> `.json`): **n 148-193, may only RISE** (a better equity path can only release `open_refused_daily_cap`, which fired 29x at D0; n < 148 = admission coupling broken -> rule (c)); **fee share 30.32% band 28.32-32.32** (from 75.8%); netR **+0.1983** (from +0.1071); net **$4.4995** (from $1.6116); PF **1.1963** (from 1.0647); P(exp<=0) **0.1697** (from 0.3723); DD **23.27%** closed-chain band 20.27-26.27 (engine reads ~1-2pp over the closed chain, the XRP D2/D3 pattern); WR **32.4%** (0 flips predicted); freq 1.73/day printed, unscored; rolling-8h carried from D0 (11, re-read from the run, VOID if >12). **PREDICTED VERDICT: 3/5 PASS** (expectancy, P, PF) / **2 FAIL** (fee share 30.3% vs 25% bar, DD 23.3% vs 20% bar) — the maker lever is predicted to be necessary but NOT sufficient, so D1 is registered as a measurement, not a freeze. Decision rules registered NOW: **(a)** bands hold -> fee lever EXHAUSTED for this cell too; D2 must move the two remaining terms (share denominator = GROSS move, and the equity path behind DD) and may never touch fee rates again. **(b)** bands miss -> BOTH numbers recorded, mechanism named, no re-fit; first suspect is the XRP D1 mechanism (a resting entry fills at the signal level, so gross moves too and the fee-only arithmetic does not hold). **(c)** n < 148 -> the wall-inert premise is false: dump the funnel and stop. | **RAN 2026-10-29 04:06-04:37** (log: `data/reports/doge_scalp_dev_D1_2026_10_29.log`, checkpoint `doge_scalp_dev_last_run.json`; banner verified `entry=rest p=1.0 tp-exit=maker sl-exit=maker`, capital $25, no other env). **VERDICT: FAIL — but 4 of 6 lines now PASS, up from 1.** Bands: **n=148 = the floor** of [148,193] (rule (c) not tripped); **fee share 28.5% INSIDE band 28.32-32.32** (from 75.8%); **DD 23.3% INSIDE band 20.27-26.27**; **netR +0.1983 = the prediction exactly** (from +0.1071); **P(exp<=0) 0.1539 vs predicted 0.1697** (now PASSES the 0.20 bar); **PF 1.2130 vs predicted 1.1963** (now PASSES the 1.15 bar); WR 32.4% = predicted (0 flips); freq 1.73/day printed, unscored; rolling-8h 11 (ok). net **+$5.3237 on $25 (+21.29%)** vs $1.6116 at D0; fees 2.0879 against gross **7.3175** (D0 gross 6.3503). **Scored bars: 4 PASS (expectancy, P, PF, landmine) / 2 FAIL (fee share 28.5% vs 25%, DD 23.3% vs 20%) / freq held.** Decision rule (a) now FIRES: **the fee lever is EXHAUSTED for this cell** — bands held on both share and DD, so D2 may not touch fee rates. The named mechanism from XRP D1 is confirmed here too: gross moved 6.3503 -> 7.3175 because a resting entry fills at the signal level, which is why fees landed at 2.0879 rather than the counterfactual's 1.9252. **D2 must move GROSS and the equity path** — geometry, hold time, session, or a quality filter — to close 28.5%-><=25% (i.e. gross >= 8.35 at this fee level) and 23.3%-><=20%. Registered before any D2 run. |
| **D2** | 2026-10-29 | **Quality-filter lever — the ONLY lever rule (a) still allows: entry-confidence floor, fee rates untouched.** env = `AEGIS_MIN_ENTRY_CONFIDENCE=75`, everything else identical to D1 (maker legs, capital $25, no risk cap, no conf gate besides this floor, 2 slots, 5% daily cap). **75 is not a scanned value**: it is the highest confidence threshold already registered for this exact symbol — `config/strategy_config.py`'s DOGE `min_confidence` map carries 75 for Donchian Breakout, Squeeze Breakout, FVG and Breakout — and D0 ran with the floor at 0 (`legacy off`), which bypassed every strategy's own map. | **PRE-REGISTERED 2026-10-29, computed off D1's checkpoint BEFORE launch** (`data/reports/d2_doge_scalp_conf_floor_counterfactual.py` -> `.json`): **n 122-152, 137 predicted** (11 of D1's 148 trades sit below 75); **fee share 23.12% band 21.12-25.12** (from 28.5%); netR **+0.2402**; net **$6.5113**; PF **1.2869**; P(exp<=0) **0.0961**; DD **23.57%** closed-chain band 20.57-26.57; WR **33.6%**; freq 1.60/day printed, unscored; rolling-8h carried from D1 (11, VOID if >12). **PREDICTED VERDICT: 4/6 scored lines PASS** (expectancy, P, PF, **fee share — first time this bar passes**) / **1 FAIL (DD 23.57% vs 20%)** / freq held. Decision rules registered NOW: **(a)** bands hold -> the floor is a REAL lever and fee share is finally inside the bar; drawdown becomes the SOLE remaining bar, so D3 must attack the losing-run structure (streak / daily cap / exposure) and may touch neither fee rates nor the floor again. **(b)** bands miss -> BOTH numbers recorded, mechanism named, no refit; suspects in order: the filter changes ADMISSION not just membership (dropped trades free slots other signals fill), then the equity path re-pricing later trades. **(c)** n < 122 -> the filter is not a pure subset in the engine: dump FUNNEL and stop. **Recorded transparently, NOT registered:** on this same D1 ledger a floor of 80 reads n=99, PF 1.4365, share 17.29%, DD 16.54%, P 0.0503 — all five bars. It is deliberately not the registered value, because picking the threshold because it clears the bars is fitting the dev window; if D2's bands hold, a higher floor becomes a properly registered D3 claim tested on the untouched holdout. | *Registered 2026-10-29 before launch; result to be filled by the run.* |
| **D2** (run) | 2026-10-29 | **RAN 05:31-05:55 UTC** (log: `data/reports/doge_scalp_dev_D2_2026_10_29.log`, checkpoint `doge_scalp_dev_last_run.json`, D1's checkpoint preserved as `doge_scalp_dev_D1_checkpoint.json`; banner verified `min conf 75` + `entry=rest p=1.0 tp-exit=maker sl-exit=maker`, capital $25, holdout 62249 candles not loaded). **VERDICT: FAIL — 4/6 scored lines PASS, unchanged in COUNT from D1, and the fee-share band MISSED.** **Rule (b) fires: BOTH numbers recorded, mechanism named, nothing refitted this round.** Band vs actual: **n 141 vs band [122,152] — INSIDE**; **DD 23.9% vs band 20.57-26.57 — INSIDE**; **fee share 27.1% vs band 21.12-25.12 — OUTSIDE (over by 1.98pp)**; netR +0.2115 vs predicted +0.2402; PF 1.2269 vs predicted 1.2869 (still >= 1.15, PASSES); P(exp<=0) 0.1418 vs predicted 0.0961 (still <= 0.20, PASSES); WR 32.6% vs 33.6%; net +$5.3168 vs predicted $6.5113; freq 1.65/day printed, unscored; rolling-8h 10 (ok). **MECHANISM (pre-registered suspect (b)(1), now confirmed): the filter is NOT a pure subset.** It removed 11 of D1's 148 but the run produced **141, four MORE than the 137 the ledger predicted** — dropped trades free their slots and other signals fill them. Fees landed almost exactly where predicted (**1.9451 vs 1.9373, +0.4%**) while **gross came in 14% low (7.1855 vs 8.3796)**, because the replacing trades carry less gross move per trade. Fee share = fees/gross, so the miss is entirely a GROSS miss, not a fee miss — which is consistent with D1's rule (a) that fee rates are exhausted. **Scored bars: 4 PASS (expectancy +0.2115R, P 0.1418, PF 1.2269, landmine) / 2 FAIL (fee share 27.1% vs 25%, DD 23.9% vs 20%) / freq held.** Direction of travel D0 -> D1 -> D2: share 75.8% -> 28.5% -> 27.1%; PF 1.0647 -> 1.2130 -> 1.2269; netR +0.1071 -> +0.1983 -> +0.2115; P 0.3723 -> 0.1539 -> 0.1418; DD 27.1% -> 23.3% -> 23.9%. **No D3 is registered yet**: rule (b) requires this miss to be read before any new knob, and the two remaining bars (share, DD) both trace to the same term — gross per trade against a 25-loss streak. |
| **D3** | 2026-10-29 | **Session-block lever - ONE knob, and the third of the four levers D1 rule (a) named (geometry, hold time, session, quality filter). D1 used fee rates, D2 used the quality filter; the session block is the lever this cell has never tried.** env = `AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK`, everything else identical to D2 (maker legs, `AEGIS_MIN_ENTRY_CONFIDENCE=75`, capital $25, no risk cap, 2 slots, 5% daily cap). The block is **07:00-21:00 UTC**, chosen by reading `decision/session_engine.py`'s published map **before any sweep**: ASIA 40/40 and AFTER_HOURS 30/35 are the only two windows below 85, while LONDON 90/85, LONDON_NEWYORK 100/100 and NEWYORK 85/90 are not - so the cutoff is the engine's own >=85 liquidity/volatility tier, not a threshold fitted to this cell's outcomes. It attacks D2's named mechanism directly: admission is cut by TIME rather than by score, so a dropped trade cannot be backfilled by a thin-session substitute the way D2's filter allowed (D2 measured that substitution - predicted 137, ran 141). |
| **D3** (pre-registered) | 2026-10-29 | **PRE-REGISTERED, computed off D2's checkpoint BEFORE launch** (`data/reports/d3_doge_scalp_session_counterfactual.py` -> `.json`): **n 98, band [73, 123]** - 43 of D2's 141 opened outside the block; the band is deliberately wide because D2 proved substitution is real, and a collapse below 73 means admission coupling (rule (c)). **fee share 18.49% band 16.49-20.49** (from 27.1%); netR **+0.2886**; net **$5.9293**; PF **1.3763**; P(exp<=0) **0.0742**; CI lower -0.0211; DD **18.0%** closed-chain band **15.0-21.0** (from 23.9%); WR **34.7%**; longest loss streak **19** (from 25); freq **1.15/day** printed, unscored; rolling-8h carried from D2 (10, **VOID if >12**). **PREDICTED VERDICT: 6/6 scored lines PASS on the conditional subset** - registered as a MEASUREMENT, not a freeze, for two stated reasons: the subset is conditional and D2 already proved the engine does not honour subsets, and a prediction that clears every bar on dev is exactly the claim the untouched holdout exists to test. Decision rules registered NOW: **(a)** bands hold -> the session block is a REAL lever and gross per trade - the term D1 rule (a) named - has moved; whatever bar is left defines D4, and D4 may touch neither fee rates nor the floor nor the session block again. **(b)** bands miss -> BOTH numbers recorded, mechanism named, no refit; suspects in order (1) substitution again, so gross did not rise as the pure subset says (2) the equity path re-prices later trades (3) the losing runs are not session-structured. **(c)** n < 73 -> the time filter is not a pure subset either; dump FUNNEL and stop. **Correction to the D1/D2 artifacts, recorded here:** both counterfactual scripts compared `dd_pct` (a percentage, 23.57) raw against `DD_BAR` (a fraction, 0.20). It read False at D2 - the right verdict for the wrong reason - and would read False for any genuinely passing drawdown. Both converted 2026-10-29 before this registration; no recorded D1 or D2 number changes. | *Registered 2026-10-29 before launch; result to be filled by the run.* |
| **D3** (run) | 2026-10-29 | **RAN 09:02-09:47 UTC** (log: `data/reports/doge_scalp_dev_D3_2026_10_29.log`, checkpoint `doge_scalp_dev_last_run.json`, D2's checkpoint preserved as `doge_scalp_dev_D2_checkpoint.json`; banner verified `AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK` + `min conf 75` + `entry=rest p=1.0 tp-exit=maker sl-exit=maker`, capital $25, holdout 62249 candles not loaded). **VERDICT: PASS - 6/6 scored lines, the first cell in this loop to clear every bar, and every band held.** Band vs actual: **n 100 vs [73,123] INSIDE**; **fee share 17.1% vs 16.49-20.49 INSIDE** (from 27.1%); **DD 16.2% vs 15.0-21.0 INSIDE** (from 23.9%); netR **+0.2614** vs predicted +0.2886; PF **1.4260** vs +1.3763; P(exp<=0) **0.0598** vs 0.0742; WR 34.0% vs 34.7%; **longest loss streak 19 = predicted 19 exactly**; freq 1.17/day printed, unscored; rolling-8h 8 (ok, void>12); CI lower -0.0157. **Scored bars: 6 PASS (expectancy +0.2614R, P 0.0598, PF 1.4260, fee share 17.1%, DD 16.2%, landmine) / 0 FAIL / freq held.** **Decision rule (a) FIRES: the session block is a REAL lever for this cell** - it moved gross per trade, which is the term D1 rule (a) named, and it did so without touching fee rates, the confidence floor, or any geometry. Direction of travel D0 -> D1 -> D2 -> D3: share 75.8% -> 28.5% -> 27.1% -> **17.1%**; PF 1.0647 -> 1.2130 -> 1.2269 -> **1.4260**; netR +0.1071 -> +0.1983 -> +0.2115 -> **+0.2614**; P 0.3723 -> 0.1539 -> 0.1418 -> **0.0598**; DD 27.1% -> 23.3% -> 23.9% -> **16.2%**; loss streak 22 -> 25 -> 19. Funnel shows `gate_session_allowlist` firing 13,723 times - the lever is measurably in force, not inert. **DISPOSITION: FREEZE CANDIDATE.** Per section 6 the next step is ONE pre-registered one-shot on the untouched holdout (62,249 candles), written BEFORE it runs. **This does not make DOGE tradeable at $2.80** - the capital arithmetic in docs/GO_LIVE_2026_10_31.md still needs $7.96 for one lot; a passing dev window and an executable position are two independent gates. |
| **HOLDOUT** (pre-registered) | 2026-10-29 | **ONE-SHOT ON THE UNTOUCHED TAIL, registered BEFORE it runs** (section 6). Runner: `python -X utf8 -m tools.doge_scalp_holdout_eval` -> `data/reports/doge_scalp_holdout_last_run.json`. It loads ONLY candles with `time >= DEV_END_UTC` (2026-09-16, imported from the dev harness so the Phase-C split cannot drift); the 123,131 dev candles are never opened. **FROZEN D3 CONFIG, set before the engine import:** `AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK`, `AEGIS_MIN_ENTRY_CONFIDENCE=75`, `AEGIS_BACKTEST_ENTRY_LEG=rest` `AEGIS_MAKER_FILL_PROBABILITY=1.0`, `AEGIS_TP_EXIT_LEG=maker`, `AEGIS_SL_EXIT_LEG=maker`, capital $25, SCALP, 2 slots, 5% daily cap. **PASS/FAIL RULES, fixed now:** the SAME six scored bars as section 5 with NO wording changed - net expectancy after costs > 0 AND P(exp<=0) <= 0.20; PF >= 1.15; fee share <= 25%; drawdown <= 20%; landmine score >= -0.15R with n >= 20; frequency >= 2.0/day **printed, unscored** (the standing operator hold). Void rule unchanged: rolling-8h > 12 voids the run regardless of every other bar. **PREDICTIONS (observations, NOT pass criteria):** n ~50 (D3 ran 1.17/day over 85.5 dev days; the holdout is ~43 days) with **n < 20 scored as BASELINE ONLY - a reported outcome that is neither pass nor miss, and which does NOT spend the sample**; fee share 17.1%; DD 16.2%; PF 1.426; netR +0.2614. **DECISION RULES, registered now:** (a) all bars hold -> the cell is HOLDOUT-CONFIRMED and moves to section 7 (paper, >= 30 closed outcomes); it does NOT by itself authorise live trading, and DOGE still cannot size one lot at $2.80. (b) any bar misses -> BOTH numbers recorded, the failure named, **NO retuning follows**: this tail is the only unseen sample the cell has, and revising against it would spend it exactly as DOGE SWING and ETH SWING already spent theirs. (c) n < 20 -> baseline, holdout NOT spent, cell stays NOT READY. (d) void -> recorded as VOID, not as a pass. **Nothing in the decision path may change between this registration and the run** - the D3 config and the engine it was measured on are what is being tested. |
| **HOLDOUT RESULT** | 2026-10-29 | **ONE-SHOT RUN, verdict binding.** 62,610 candles = 43.5 days, frozen D3, dev tail never loaded. **MISS, and a wide one:** net expectancy **-0.3778R** (bar required > 0), P(exp<=0) **0.9660** (<= 0.20), PF **0.5933** (>= 1.15), drawdown **30.4%** (<= 20%), n=68, win rate **17.6%**, net **-19.27%** (-4.8182 on $25), max loss streak **19**, 95% CI lower **-0.139**, frequency 1.56/day (unscored), rolling-8h max 9 (not void, ceiling 12). Fee share prints -18.9% only because gross was negative (-4.06); the fee AMOUNT was 0.7665 on $25, so **cost was never the failure — direction was.** Decision rule (b) applies: both numbers recorded, **NO retuning follows**. DOGE SCALP is closed as **NOT READY** and its dev tail is spent, joining DOGE SWING and ETH SWING. Artifacts: `data/reports/doge_scalp_holdout_last_run.json`, `data/reports/doge_scalp_holdout_2026_10_29.log`. |

## Round log — ETH SCALP

| Round | Date | Registered change / hypothesis | Registered prediction | Result |
|---|---|---|---|---|
| **D0** | 2026-10-27 | **Reproduce only.** Same contract, capital $50. | Same as DOGE (baseline). ETH's published SCALP summary is 5 trades — supply is the open question, and D0 answers it with a number. | **BASELINE ONLY (n=6 < 20, no verdict)** — 0.07/day, win 16.7%, net **-0.4658R** (gross -0.3333), PF 0.7299, fee share -130.1%, DD 2.1%, P(exp<=0)=0.7371, 95% CI lower -0.4316, avg win/loss +3.000R/-1.000R, loss streak 3, rolling-8h 1. The open question (supply) is answered: **ETH SCALP dev supply is ~6 trades / 85d = 0.07/day -- two orders of magnitude under the held 2/day floor; expectancy is negative in the only data we have.** Funnel: candidate_invalid 122157 / gate_strategy_invalid_late 117358 / strategy_fired 4907 / candidate_valid 108 / verdict_execute_grade 7. Log: `data/reports/eth_scalp_dev_D0_2026_10_27.log`. |

## Round log — XRP SCALP

| Round | Date | Registered change / hypothesis | Registered prediction | Result |
|---|---|---|---|---|
| **D0** | 2026-10-27 | **Reproduce only.** Same contract, capital $100. Window: the boundary stands; the loader's actual dev count printed by D0 becomes the registered split. | Same as DOGE (baseline). Published XRP SCALP expectancy is **−0.59** with WR 8% — D0 must land in the same direction; if it does not, the data path, not the strategy, is what gets diagnosed first. | **FAIL — n=210 (full sample), 2.30/day, win 30.0%, net -0.1433R (gross +0.0571), PF 0.8077, fee share 530.1%, DD 48.7%, P(exp<=0)=0.9263, 95% CI lower -0.3242, avg win/loss +2.524R/-1.000R, max loss streak 24, rolling-8h 12 (at the boundary; void only if >12). PASS: landmine (n>=20). FAIL: expectancy, P, PF, fee share, DD. Freq 2.30/day printed, held unscored (operator hold). Published expectation (WR 8%, expectancy -0.59) is matched in DIRECTION — data path healthy — but magnitude is far worse: fees 36.21 against gross move 6.83, i.e. the SCALP trade geometry is ~5x smaller than one round trip of cost. First hypothesis candidates per contract: fee share (530%) and the strategy filter, gate_strategy_invalid_late 124156 vs strategy_fired 6494. Full funnel in the log: candidate_invalid 125850 / decided_wait 124246 / candidate_valid 4800 / verdict_execute_grade 429 / leverage_clamped_to_ceiling 636 / open_refused_daily_cap 45. Log: `data/reports/xrp_scalp_dev_D0_2026_10_27.log`. |
| **D1** | 2026-10-28 | **Fee-share lever — ONE knob, the DOGE/XRP SWING D2/D6 precedent: passive/maker execution legs.** env = `AEGIS_BACKTEST_ENTRY_LEG=rest`, `AEGIS_MAKER_FILL_PROBABILITY=1.0`, `AEGIS_TP_EXIT_LEG=maker`, `AEGIS_SL_EXIT_LEG=maker`; everything else unchanged (no risk cap, no conf gate, 2 slots, 5% daily cap, legacy risk map). Fill model: p=1.0 rest is the repo's registered rest-candidate assumption, so the FILL SET is identical to D0 and only fee RATES move: 0.000590 taker -> 0.000236 maker on every leg = every fee exactly x0.4. | **PRE-REGISTERED 2026-10-28, computed off D0's checkpoint BEFORE launch** (`data/reports/d1_xrp_scalp_maker_counterfactual.py` -> `.json`): **n 210-255, may only RISE** (better equity path releases `open_refused_daily_cap`, which fired 45x at D0; n < 210 = admission coupling broken -> rule (c)); **fee share 212.04% band 210.04-214.04** (from 530.1%); netR **-0.0221** (from -0.1433); PF **0.9461** (from 0.8077); P(exp<=0) **0.6475** (from 0.9263); DD **35.75%** closed-chain band 32.75-38.75 (engine reads ~1-2pp over the closed chain, the D2/D3 pattern); WR **30.0%** (sign flips predicted: 0); freq 2.30/day printed, unscored; rolling-8h carried from D0 (12, void only if >12). **PREDICTED VERDICT: still 0/5 PASS.** The prediction is the point: the maker lever is necessary but arithmetically INSUFFICIENT — at fee x0.4 the share floor is 212% because the binding term is the GROSS move (6.8313 over 210 trades = $0.033/trade) against $0.069/trade of maker cost. Decision rules registered NOW: **(a)** bands hold -> the fee lever is EXHAUSTED; the next registered hypothesis must move GROSS (geometry, hold time, session, or a strategy/quality filter) and may never touch fee rates again; the structural statement goes to the operator: XRP SCALP gross edge ~$0.067/trade vs maker cost ~$0.069/trade. **(b)** bands miss -> BOTH numbers recorded, mechanism named, no re-fit this round. **(c)** n outside [210,255] or n < 210 -> the wall-inert premise is false: dump the funnel and stop before any further change. | **RAN 2026-10-28 14:14-14:25** (log: `data/reports/xrp_scalp_dev_D1_2026_10_28.log`, checkpoint `xrp_scalp_dev_last_run.json`; banner verified `entry=rest p=1.0 tp-exit=maker sl-exit=maker`, capital $100, no other env). **VERDICT: FAIL — VOID (overtrade: rolling-8h = 17 > 12).** n=223 IN band [210,255] (mechanism held: `open_refused_daily_cap` 45 -> 30, admission released trades, never removed them), freq 2.44/day printed, unscored. **Bands missed — rule (b): BOTH numbers recorded, mechanism named, nothing refitted:** fee share **116.7%** vs band 210.04-214.04 (better, way outside), netR **+0.0113** vs prediction -0.0221 (crossed zero), PF **0.9869** vs 0.9461, P(exp<=0) **0.5390** vs 0.6475, DD **36.3%** engine vs band 32.75-38.75 (INSIDE), WR 31.4% vs 30.0, loss streak 20, CI lower -0.2179, fees 17.4808 on gross 14.9828. **MECHANISM (named, not fitted): the counterfactual's 'same fills, only fee rates move' premise is TRUE for admission but FALSE for entry PRICE — a resting limit entry fills at the signal level while D0's taker entry filled at the candle price, so D1's trade economics differ from the first trade onward: gross 14.98 vs the checkpoint's 6.83 (per-trade gross 0.0672 vs 0.0325), not a fee-rate effect at all.** The VOID is a second, independent mechanism: better expectancy released refused opens, clustering grew to 17 opens in 8h against the 12 void line. **Scored bars: 2 PASS (expectancy > 0 for the first time in this cell, landmine) / 4 FAIL (P, PF, share, DD); bar 6 (stress_42) not run because the run is VOID.** Direction of travel vs D0: every quality bar improved (netR -0.1433 -> +0.0113, PF 0.8077 -> 0.9869, share 530% -> 117%, P 0.926 -> 0.539, DD 48.7% -> 36.3%) — but the cell is still 4 bars short and now VOID on overtrade, so **D1 does not freeze and no holdout is spent.** Next registered round (D2) must be registered BEFORE any run, per section 4. |
