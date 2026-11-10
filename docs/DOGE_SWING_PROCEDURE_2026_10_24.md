# DOGE SWING PROCEDURE — pre-registered 2026-10-24

Status: **D0 NOT YET RUN. This file is written BEFORE the first engine
pass, per the operator's 8-step procedure (step 3: write a testable
hypothesis and set pass/fail rules before the run).**

Symbols: DOGEUSD only. Mode: SWING only. XRP and ETH are aside —
XRP has no 1m archive yet (1,482 candles = ~1 day; backfill runs
concurrently and gets its own procedure when the archive is real),
and ETH's dev window AND holdout are both SPENT (D0->D14 plus the
2026-10-24 one-shot miss — docs/ETH_SWING_PROCEDURE_2026_10_22.md
DECISION row). ETH re-opens only on fresh forward data.

## 1. Fixed test conditions (operator step 1)

- Market/mode: DOGEUSD SWING, engine path (BacktestRunner +
  AnalysisService), 1m candles with the engine's own MTF layers.
- Capital: $25 (the DOGE launcher's registered balance).
- Data: data/candles/DOGEUSD/1m.json, 178,537 candles,
  2026-06-22 -> 2026-10-24. Verified 2026-10-24: strictly monotonic
  timestamps, 2 gaps of exactly 5 minutes each (2026-08-05 13:54,
  2026-08-14 03:31) — both noted, neither crosses the dev/holdout
  boundary. Price 0.0680-0.1004.
- Fees (config/instruments.py, measured via fee_rate today):
  taker 0.059% per leg (0.05% + 18% GST), maker 0.0236% per leg.
  Taker/taker round trip = 0.118% of notional — identical structure
  to ETH, so the fee arithmetic below transfers.
- Execution model at D0: engine legacy defaults (entry taker, TP
  exit taker, no confidence gate, no risk cap, 2 concurrent slots —
  the current code defaults). Any deviation is a REGISTERED
  hypothesis round (D1+), never a silent change.
- Leverage: none manufactured. Positions sized by the risk layer,
  lot-rounded (DOGE lot = 100 DOGE).

## 2. Data and baseline check (operator step 2) — DONE pre-run

- Timestamps/gaps: verified above.
- Current published result for the cell (full archive, 2026-10-18
  export, data/backtests/DOGEUSD_SWING_latest.json): 106 trades,
  expectancy -0.0544R, P(exp<=0) 0.7858, PF by strategy: Order
  Block n=99 PF 0.806 (the bulk), Squeeze n=4 PF 2.632, FVG n=3
  PF 0.896. The cell as published is NEGATIVE — DOGE SWING has no
  frozen candidate, so this loop starts from a measured baseline,
  not from a candidate.
- Config state: SWING mode-disabled = MACD Momentum, Donchian
  Breakout, ADX Pullback (round-10 retirement + the reverted
  unmeasured re-enable). 7 strategies active, 3 of them produced
  all trades.
- D0 reproduces the CURRENT CODE on the DEV SLICE ONLY and becomes
  the baseline every later round is scored against.

## 3. Phase-C split (LOCKED before any run; do not move to fit results)

- dev = candles with time < 2026-09-16T00:00Z: 123,131 candles,
  85.5 days. (Same boundary as the ETH procedure — one boundary
  convention across both loops, registered 2026-10-22.)
- holdout = 2026-09-16 -> 2026-10-24: 55,466 candles, 38.5 days.
  NOT loaded by the dev harness. Full-archive exports in
  data/backtests have exposed the tail only in aggregate summary
  (never isolated, never used to tune DOGE parameters) — the same
  exposure the ETH holdout had when this convention was registered.
- One shot on the holdout, same bars, no retuning after.

## 4. Pre-registered bars (operator benchmark 2026-10-24)

The operator's frequency floor is the headline change vs the ETH
loop: **at least 2 trades per day**. On the 85.5-day dev window
that is **>= 171 trades**.

1. Net expectancy (pnl/risk per completed trade, after costs) > 0,
   AND bootstrap P(exp<=0) <= 0.20.
2. PF >= 1.15.
3. Fee share (fees / gross move) <= 25%.
4. **Frequency >= 2.0 trades/day** (hard floor). Rolling 8h max
   reported informationally; degenerate overtrading (>12 in any 8h)
   voids the run regardless of other bars.
5. Max drawdown <= 20% of balance.
6. Landmine: -0.15R bucket carries n>=20 (condition matrix).
7. Cost robustness: on the export, tools.stress_42 L8 (fees x1.5 +
   1 tick) and L9 (1-candle delay) each keep PF >= 1.00.

Evidence requirements (operator step 6): n>=171 on dev is the
sample bar the 2/day floor implies; a pass with n<100 is reported
as under-powered even if every other bar clears.

## 5. Tape arithmetic — the binding constraint, measured on the dev slice

DOGE dev slice (123,131 1m candles): sigma_1m = 0.0505%,
mean |H-L| = 0.0361%. First-passage (non-overlapping blocks):

| move | within 4h | within 8h | within 24h |
|---|---|---|---|
| +0.50% | 55.9% | 68.6% | 82.4% |
| +1.00% | 26.7% | 42.7% | 67.1% |
| +1.50% | 13.7% | 24.7% | 44.7% |
| +2.36% | 6.7% | 12.9% | 28.2% |

Fee arithmetic (same form as the ETH procedure):
feeR = 0.00118 / stop_fraction (taker/taker). Fee share <= 25%
requires average gross move >= 0.472% per trade.

Consequences stated BEFORE the runs:
- 2/day means an entry roughly every ~10.3 waking hours across 2
  slots — achievable only with SHORT holds. Short holds mean small
  gross moves per trade, and small gross moves push fee share UP.
  The freq floor (4) and the fee-share bar (3) are in direct
  tension on this tape; DOGE's 0.118% round trip eats 0.5%+ moves
  at 24%+.
- The escape route the ETH loop proved cheap-to-explore: passive
  entries (rest) + maker TP exits cut round trip to 0.0236%x1.5 =
  ~0.071% at p=1.0 — that is the fee side covered for moves >=
  0.28%. Whether DOGE's signal supply can sustain 2/day at
  conf>=80-quality is the empirical question D1+ answers.
- Therefore the registered lever order for DOGE mirrors ETH's
  measured sequence: D0 baseline -> confidence-tier decomposition
  -> maker-priced entries -> TP maker exit -> risk cap for the DD
  bar. One lever per round, prediction registered in the round row
  before the run.

## 6. Decision rules (operator steps 7-8)

- Dev bars all PASS -> freeze candidate config -> ONE-SHOT holdout
  with the same bars -> if holdout passes, paper-trade the frozen
  candidate (live signals, sizing, costs vs backtest assumptions).
- Dev bars FAIL after 14 documented rounds -> the cell stays out of
  live trading; the failure and the best intermediate round are
  reported, no bar is lowered to manufacture a pass.
- Holdout miss -> both numbers reported, no retuning on the spent
  tail, re-open only on fresh forward data.

## Round log

| Round | Hypothesis (registered BEFORE run) | Prediction | Result |
|---|---|---|---|
| D4 | **Frequency supply from the two GROSS-POSITIVE-but-disabled strategies: re-enable Donchian Breakout + ADX Pullback on DOGE SWING (mode_disabled SWING -> ["MACD Momentum"] only).** MACD stays disabled — its two-mode negative record (SWING PF 0.621 net -3.812; SCALP PF 0.665 net -5.044, round-10) is the repo's own retirement standard and this round does not relitigate it. Donchian+ADX were measured GROSS-POSITIVE in the same corpus (+4.472 combined with FVG) yet have never traded under the 80+ admission gate — a population they have never been measured on. One config change; everything else identical to D2 (which passed 4/6 bars). | This round's n is NOT exactly predictable (new trades do not exist yet), so the registration is directional with explicit decision rules, unlike D0-D3's arithmetic rows: **n 72 -> 85-110, freq 0.84 -> 1.0-1.3/day (still short of the 2.0 floor — supply work continues after), fee share 28-32%, netR/PF/P: holds if their 80+ tier is gross-positive (corpus prior says yes), FAILS bars 1/2 if gross-negative (as the 75-79 tier was at D0)**. Decision rules registered NOW: (a) if the round passes bars 1/2/3/5 with higher n, the roster stays and D5 continues supply work; (b) if netR/PF degrade below the D2 baseline, Donchian+ADX are retired on DOGE SWING permanently with this evidence and the honest frequency conclusion — DOGE SWING at 80+ quality structurally supplies <2/day — goes to the operator with numbers, no bar re-lowering. | **RAN 2026-10-25 00:15-00:33** (log: data/reports/doge_dev_D4_2026_10_25.log). Actual vs registered band: **n=124 (band 85-110 — supply came in higher)**, freq **1.45/day** (band 1.0-1.3), netR **+0.1397** (D2 baseline +0.2756 — HALVED), P(exp<=0) 0.1898 PASS (thin), PF **1.1892** (D2 1.3075), fee share **36.0%** (D2 28.9% — WORSE), DD 16.1% PASS, WR 34.7%, loss streak 14, net PnL +3.6251 (+14.50%). Aggregate of the marginal 52 fills: -2.5R net. **Rule (b) fired: Donchian+ADX retired on DOGE SWING with this evidence; config reverted with the record in-place (config/strategy_config.py).** Verdict 4 PASS / 2 FAIL — the same two FAILs as D2, traded: freq 0.84->1.45 bought at the price of halved per-trade quality. |
| D0 | none — reproduce current code on the dev slice (legacy defaults) | n ~80-110, freq ~1.0-1.3/day (full-archive rate 0.86/day x dev density), expectancy ~-0.05R to +0.05R (published cell is -0.054R), PF ~0.9-1.1, fee share ~45-60% | **RAN 2026-10-24 21:46-22:05** (log: data/reports/doge_dev_D0_2026_10_24.log, checkpoint: doge_dev_last_run.json). n=98, freq 1.15/day, netR +0.0705, PF 1.0480, fee share **80.1%**, P(exp<=0) 0.4125, DD 19.6%, WR 34.7%, avg +2.500R/-1.000R, loss streak 11, rolling-8h max 6. Frequency/expectancy/PF landed inside the prediction band; fee share badly worse than the predicted 45-60% (fees 3.0486 vs gross 3.8074 — fees eat 80% of a gross that is only 0.2143R/trade). Bars: FAIL P<=0.20, FAIL PF, FAIL fee share, FAIL freq; PASS expectancy, PASS DD. Decomposition (offline, checkpoint): fees = entry 1.5224 + exit 1.5262; exits 34 TP / 64 SL; feeR/trade 0.1440 vs grossR 0.2143. Confidence tiers: **75-79 tier n=31 WR 22.6% netR -0.3467 (gross NEGATIVE at -0.21R before costs)**; 80+ tier n=67 WR 40.3% netR +0.2635. Strategy mix: Order Block 90 trades +0.43 total, Squeeze 4 +0.56, FVG 4 -0.23. Holds median 2.5h; slot occupancy 13.6% — slots are NOT the frequency constraint; the funnel is (candidate_valid 3235 -> verdict_watch_unconfirmed 3073 -> verdict_execute_grade 139 -> 98 fills). Passive-leg counterfactual (rest p=1.0 + maker TP): fee share 80.1% -> 48.2% alone; on the 80+ subset -> 25.25% (still 0.25pp over the bar at the flattering bound — the fee bar is at risk for DOGE, exactly as for ETH). |
| D1 | **Admission quality: global confidence>=80 gate (AEGIS_MIN_ENTRY_CONFIDENCE=80). One env change; the 75-79 tier is measured gross-negative, so removing it must lift expectancy, PF, P(exp<=0) and fee share together (4 bars). The tier's trades are removed by admission, not by retuning any parameter.** | PRE-REGISTERED, exact arithmetic on D0's checkpoint (80+ subset, same taker cost model, bootstrap via backtesting.bootstrap): **n=67, freq 0.78/day (expected FAIL vs 2.0 floor — lever order: quality first, supply later), netR +0.2635 PASS, P(exp<=0) 0.166 PASS, PF 1.284 PASS, fee share 42.5% FAIL (improved from 80.1%), DD 13.5% PASS, WR 40.3%**. Tolerance: the engine gate applies at decision time, so n may drift a few trades from the 67-trade subset; every bar is predicted within that drift. If any bar lands outside prediction, BOTH numbers get recorded and nothing is re-fitted this round. | **RAN 2026-10-24 22:39-23:06** (log: data/reports/doge_dev_D1_2026_10_24.log, checkpoint doge_dev_last_run.json). Actual vs predicted: **n=72 vs 67 (+5 drift)**, freq 0.842/day vs 0.78, **netR +0.2164 PASS** (pred +0.2635), **P(exp<=0) 0.2285 FAIL** (pred 0.166 — MISSED the 0.20 bar by 0.0285), **PF 1.1960 PASS** (pred 1.284), **fee share 50.8% FAIL** (pred 42.5%), **DD 17.4% PASS** (pred 13.5%), WR 38.9%, avg +2.500R/-1.000R, loss streak 11, rolling-8h max 5. Funnel: open_refused_low_confidence **1,335** (the gate is doing work), approved_blocked_in_position 366 (down from 437 — freed slot time), verdict_execute_grade 139 unchanged. **Deviation explanation, recorded not fitted:** the 5 extra trades are 80+ approvals that D0 could not fill because both slots were busy at that moment — they are lower-quality members of the 80+ tier (fee share worse, PF lower), which is exactly the mechanism by which a quality gate frees admission for marginal setups. Strategy mix on the gated set: Order Block 67 (+1.266), FVG 3 (+0.025), Squeeze 2 (+0.958) — Order Block IS the supply. Verdict: **3 PASS / 3 FAIL** (P(exp<=0), fee share, freq). |
| D2 | **Fill semantics: every order EXCEPT the stop is passive — entries rest at the signal's own level (AEGIS_BACKTEST_ENTRY_LEG=rest, AEGIS_MAKER_FILL_PROBABILITY=1.0) and TAKE PROFIT exits are resting limits (AEGIS_TP_EXIT_LEG=maker).** One hypothesis about fill semantics, exactly as ETH D14. p=1.0 is the repo's REGISTERED rest-candidate assumption (decision/risk/maker_fee_wall already credits maker rates to rest candidates; tools/maker_floor_ab.py derives the maker floor from it), not a value fitted to this bar — and the procedure's paper-trade step has to measure the REAL fill rate before go-live. STOP exits stay taker (a stop crosses the book by construction). | PRE-REGISTERED, exact arithmetic on D1's checkpoint (n=72): **n=72 unchanged (fill hash never gates a trade), freq 0.842/day FAIL (supply lever is later), fee share 50.8% -> 30.3% FAIL (still 5.3pp over the bar), netR +0.2162 -> +0.2754 PASS, P(exp<=0) 0.2285 -> 0.1525 PASS, PF 1.1961 -> 1.2894 PASS, DD 17.3% -> 15.8% PASS, WR unchanged 38.9%**. Downside band at the canonical mid-point p=0.7: fee share 34.9%, netR +0.2624, P=0.169, PF 1.267 — every bar still in the same PASS/FAIL column, so the verdict does not depend on the fill-rate assumption. **Fee share remains the structural bar for DOGE: even at the flattering p=1.0 bound the 44 taker stop exits keep it over 25%; if D2 misses by >2pp the gap is the stop-leg cost and the next round is a geometry/gross-move lever, not more fee fitting.** | **RAN 2026-10-24 23:07-23:34** (log: data/reports/doge_dev_D2_2026_10_24.log). Actual vs predicted: **n=72 EXACT** (fill semantics never gated a trade, as registered), freq 0.84/day, **fee share 28.9%** (pred 30.3% — the bound held, 3.9pp over the bar), **netR +0.2756** (pred +0.2754), **P(exp<=0) 0.1432** (pred 0.1525), **PF 1.3075** (pred 1.2894), **DD 15.5%** (pred 15.8%), **WR 38.9% EXACT**, net PnL +3.5007 (+14.00%), fees 1.4199 vs gross 4.9189. Gross came in 7.7% above the D1-derived figure (4.9189 vs 4.5676) because the maker entry leg lowers the fee-wall stop floor (0.472% -> 0.330%), so geometry produced slightly different stops on the same 72 fills — recorded, not fitted. Verdict **4 PASS / 2 FAIL** (fee share 28.9%, freq 0.84). |
| D3 | **Geometry: TP 2.5R -> 3.5R for DOGE SWING only (SWING_TP_R_BY_SYMBOL["DOGEUSD"]=3.5, the same per-symbol seam ETH D6b used).** Mechanism: the fee-share bar is a GROSS-side problem — D2's feeR 0.0857 vs grossR 0.3611 needs grossR >~0.343 at ratio-of-sums — while avg win is pinned at EXACTLY 2.500R, i.e. the tail is truncated for free. A wider TP raises gross$ per winner without touching entry or exit costs. Nothing else changes (no new strategies, no admission change, stops untouched). | PRE-REGISTERED from a VALIDATED tape counterfactual: 72 D2 trades replayed from opened_at against first touch of the original SL vs the new TP (72h cap). **Validation: at 2.5R the replay reproduces D2 exactly — WR 38.9%, grossR +0.3611, share 28.9%.** Prediction at 3.5R: **WR 33.3%, grossR +0.443, fee share ~22.4% PASS (first time under the bar), netR ~+0.30 PASS, PF ~1.4-1.5 PASS, P(exp<=0) ~0.10-0.12 PASS, freq 0.84/day FAIL unchanged (supply is a separate lever), DD UNCERTAIN: simplified walk says ~25% vs D2's actual 15.5%** because losers are held longer. Tolerance: replay ignores the engine's trailing/breakeven policy and sizes at actual risk$; expect +-3pp WR, +-2pp share. **If DD > 20% the round FAILS on DD and D4 is the pre-registered hard risk-cap lever (ETH D13 arithmetic: R-based bars invariant, only %-of-balance metrics scale) — NOT a TP re-fit.** | **RAN 2026-10-24 23:37-23:57** (log: data/reports/doge_dev_D3_2026_10_24.log). **REFUTED — and badly.** Actual: **n=66** (pred 72), **WR 21.2%** (pred 33.3%), **grossR -0.0455 NEGATIVE** (pred +0.443), **netR -0.1369 FAIL** (pred +0.30), **P(exp<=0) 0.7446 FAIL**, **PF 0.8307 FAIL** (pred 1.4-1.5), **DD 23.6% FAIL**, freq 0.77/day FAIL, loss streak **25** (was 11), fee share numerically -170.7% (gross negative makes the ratio meaningless — a 'PASS' on that bar is spurious and must not be read as one). avg win +3.500R / avg loss -1.000R (exits clean at the new targets). **Method lesson, recorded for future rounds: the tape replay is faithful ONLY for levers that do not feed back into admission. TP distance changes CONFIDENCE (funnel deltas vs D2: candidate_valid 3235->3463, open_refused_low_confidence 1335->1151, verdict_execute 139->144) and changes hold length, which doubled slot blocking (366->674) — so both the trade SET and the admission population moved, first-order effects the replay cannot see.** TP 3.5R for DOGE is refuted; the dict entry gets reverted (restoring the D2 baseline), NOT re-fitted. | |
| D5 | **Exit model: binary -> managed (AEGIS_EXIT_MODEL=managed, defaults: breakeven at +1R, trail 1.2 ATR, partial ladder 30/30/40).** The operator's explicit ask is losers closed at minimum/negligible loss or breakeven; managed is the repo's own alternative exit model — ONE switch, the same policy object the live path uses (decision/exit_policy.py ExitPolicy.from_env; backtest engine delegates to it, backtest_engine.py:1204). Everything else identical to D2 (conf>=80 + passive legs). | DIRECTIONAL registration (after D3, no replay-based numbers for levers that feed back into admission — the exit path changes hold length): **avg loss -1.00R -> expected ~-0.4 to -0.7R (BE+trail convert would-be losers into ~0R), WR 38.9% -> up, avg win 2.5R -> expected BELOW 2.5R (partials + trail cut the tail), netR/PF/P expected to IMPROVE vs D2, DD expected to IMPROVE, fee share UNCERTAIN (gross falls while three partial legs multiply exit fees), freq ~0.84-1.1/day (shorter holds free slot time) — still short of the 2.0 floor**. Counting caveat registered NOW: managed partials may emit multiple rows per position; if completed_trades counts rows rather than positions, n/freq are read as ROWS and the freq bar is judged on unique signal_ids. Decision rules: netR and PF above the D2 baseline with DD <=20% -> managed becomes the frozen candidate's exit model regardless of fee share; netR/PF below baseline -> binary stays, managed closes with this evidence. | **RAN 2026-10-25 00:49-01:07** (log: data/reports/doge_dev_D5_2026_10_25.log, checkpoint doge_dev_last_run.json). **REFUTED — the registered rule fired: netR/PF below baseline -> binary stays, managed CLOSES with this evidence (env-only switch; nothing on disk to revert).** Actual: n=87 (registered row-vs-signal caveat CHECKED: 87 rows = 87 unique signal_ids, so freq is honest), freq 1.02/day, **netR -0.0311 FAIL** (D2 +0.2756; gross/trade +0.0647 vs D2 +0.3611 — the 2.5R tail WAS the edge), **P(exp<=0) 0.6997 FAIL**, **PF 0.8790 FAIL**, **fee share 153.1% FAIL** (fees 1.7315 > gross 1.1307: three partial legs multiply exit fees while gross/trade collapsed 5.6x), **DD 8.0% PASS** (the one true improvement), WR 42.5% (up from 38.9%), avg +0.594R/-0.429R, net PnL -0.5997 (-2.40%), loss streak 9, rolling-8h max 7. Exit mix: **56 STOP LOSS / 31 PARTIAL TARGET 1 — no trade ever reached the full target**, avg hold 25.3 min (D2 median 2.5h). Strategy mix: Order Block 82 trades **-0.85 net** (the D2 workhorse went net-negative once the tail was cut), FVG +0.05, Squeeze +0.20. Mechanism recorded: BE+partials buy the loss-side goal (avg loss -0.43R, DD 8.0%, streak 9) by deleting the income side — the operator's 'close losers small' ask is met only at the cost of expectancy. Verdict **2 PASS / 4 FAIL** (bars 1, 2, 3, 4 fail; only 5 and landmine pass). |
| D6 | **Stop-leg repricing: AEGIS_SL_EXIT_LEG=maker (new engine knob, backtesting/backtest_engine.py; tests/test_sl_exit_leg.py, 3 cases, alongside the untouched TP-leg suite — 6/6 green, core.syntax_verify 336 sources clean).** STOP LOSS exits priced at the maker rate: the engine already fills stops BY TOUCH at the stop price, and a stop-limit resting AT that price earns maker on touch — the same registered rest-candidate assumption (p=1.0) D2's entries run at. Repricing ONLY: the fill decision, exit prices, fill hash and admission are untouched (no fee gate fires in this cell — gate_fee_wall and gate_tp_distance_floor are 0 in every recorded dev run), so n/freq/WR are identical by construction. Default taker = legacy for every other launcher. The touch/gap mix is carried as the registered p=0.7 downside band; the PAPER TRADE must measure the real touch/gap mix before go-live. | PRE-REGISTERED, exact arithmetic off the D2-REPRODUCTION ledger (determinism gate 7/7 vs the recorded D2 row — n=72, netR +0.2756, PF 1.3075, share 28.9%, WR 38.9%, net PnL +3.5007 all EXACT; repro log data/reports/doge_dev_D2repro_2026_10_25.log, script data/reports/d6_fee_counterfactual.py, rates taker 0.000590 / maker 0.000236, 44/72 SL exits): **n=72 EXACT, freq 0.84/day FAIL (unchanged by construction — D7 is the supply lever), fee share 28.9% -> 19.4% PASS (fees 1.4199 -> 0.9554, saved 0.4645), netR +0.2756 -> +0.3033 PASS, PF 1.3075 -> 1.3631 PASS, P(exp<=0) 0.1432 -> 0.1095 PASS (bootstrap seed 0 on adjusted pnls), DD 15.5% -> ~14.5% PASS (closed-chain recompute, +-0.3pp vs the engine's open-equity treatment), WR 38.9% unchanged, CI lower -0.0306.** Downside band p=0.7: fees ~1.095 -> share ~22.3% still PASS — the verdict does not depend on the fill-rate assumption. Tolerance: n exact; share +-1pp; netR/PF +-0.005. Decision rules registered NOW: (a) share <=25% with bars 1/2/3/5 held -> the FEE BAR IS CLOSED and D7 (supply) becomes the single open bar; (b) share misses by >2pp -> the gap is NOT stop-leg cost and the next lever is geometry/gross, not more fee fitting; (c) n or freq moved -> the 'no fee gate fires' premise is wrong: record the funnel deltas and investigate BEFORE any re-fit. | **RAN 2026-10-25 12:02-12:34** (log: data/reports/doge_dev_D6_2026_10_25.log; checkpoint overwritten with D6). Actual vs registered: **n=72 EXACT**, freq 0.84/day FAIL (as registered), **fee share 20.3% PASS** (pred 19.4%, +0.9pp inside the +-1pp band — **RULE (a) FIRED: THE FEE BAR IS CLOSED**), **netR +0.3033 PASS EXACT** (pred +0.3033), **PF 1.3424 PASS** (pred 1.3631 — OUTSIDE the +-0.005 band: BOTH numbers recorded here, nothing re-fitted), **P(exp<=0) 0.1196 PASS** (pred 0.1095), **DD 14.8% PASS** (pred ~14.5%), WR 38.9% unchanged, loss streak 11, rolling-8h 5, net PnL +3.7966 (+15.19%), fees 0.9697 (pred 0.9554), CI lower -0.0334. **Rule (c) checked: funnel EXACTLY D2's** (candidate_valid 3235, watch 3073, execute 139, blocked 366, low-conf 1335) — admission coupling absent, premise held. **Accounting anomaly, recorded NOT fitted:** gross moved 4.9189 -> 4.7654 (-3.1%) although the prediction said price side untouched — decomposition shows the lever itself worked (SL exit fees 0.7742 -> 0.3168, +2% off rate arithmetic = per-order rounding) while avg gross R stayed EXACT +0.3611 with n/WR/streak exact — **mechanism PINNED offline, no rerun needed**: sizing is balance-driven with lot rounding — qty = round_quantity_to_lots(symbol, min(balance x 1% / stop_dist, balance x lev x 0.25 / entry)) (decision/risk/position_size.py) — verified against the D6 ledger (fit 71/72 rows at record precision; balance chain links exact; risk = qty x stop_dist holds). D6's fee savings (0.4645, all on STOP LOSS trades) shift every LATER balance upward, moving later trades across 100-lot rounding thresholds by +-100 qty; gross$ = price-move x qty moves with it, while every price-distance metric (entry/exit/dist -> all R multiples, WR, exits) is bit-identical — exactly the observed signature (avg gross R +0.3611 EXACT, n/WR/streak EXACT, gross$ -3.1%). Offline chain reconstruction (subtract the per-SL saving, re-derive qty) reproduces the direction and comparable magnitude (-0.1175 of the -0.1535); the residual is one row's stop precision. A preserved-ledger rerun remains available to pin the last 0.03 but is NOT required: **the verdict is robust — at gross UNCHANGED (4.9189) share = 19.7% still PASS**, and PF/P/netR are pnl-based. Nothing re-fitted. Verdict **5 PASS / 1 FAIL — only bar 4 (freq 0.84 vs 2.0) remains open. D7 is now the single open lever: supply.** |
| D7 | **Confirmation rule: SWING drops TRIGGER, keeps volume AND mtf (lockstep edit of both copies: decision/decision_engine.py confirmation authority + decision/verdict_engine.py SWING branch; tests/test_decision.py pins BOTH directions — vm ADMITTED, tm still WATCH; 31/31 green, syntax_verify 336 clean).** Evidence registered: D8's own split (volume-confirmed +0.235R n=52 vs volume-less -0.017R n=17) + the DOGE chain diagnostic above (blocked pool: mtf set on 100% of ticks, trigger missing on 91%, volume on 81%; the vm population = 28 sampled ticks, 14 at conf>=80, x20 ~ 560 engine ticks / ~280 conf>=80). Trigger-drop is the ONLY loosening that admits the measured-positive population while excluding BOTH measured-negative ones (m-only and tm stay blocked — volume still required). One rule change; D6's config identical (conf>=80, rest p=1.0, TP maker, SL maker). | DIRECTIONAL registration (admission changes; dedup across candles and tier passage are engine-only facts, so exact n is not predictable — same class as D4): **supply n 72 -> 95-135, freq 0.84 -> 1.1-1.6/day (band: vm pool with dedup factor 2-4 x tier passage 40-70% — still expected SHORT of 2.0; the funnel delta answers the real unlock), funnel verdict_execute_grade 139 -> 160-260, watch_unconfirmed 3073 -> ~2500-2800.** Quality: netR/PF/P expected to HOLD vs D6 (+0.3033 / 1.3424 / 0.1196) IF D8's positive prior transports to this cell; fee share 19-23% (band includes the D6 gross anomaly's +-3%); DD <=18% directional; rolling-8h may rise from 5-7 and must stay <=12 (void rule). Decision rules registered NOW: (a) freq >=2.0 with bars 1/2/3/5 held -> ALL BARS PASS -> freeze candidate -> ONE-SHOT holdout per section 6; (b) freq improves to >=1.1 but <2.0 with quality held -> rule STAYS (supply at no quality cost) and D8's supply list is PRE-STATED: (i) engine-measured dedup/tier split of the vm unlock from this run's funnel, (ii) the m-only pool ~2100 ticks is EXCLUDED (no positive prior, D8), (iii) roster breadth refuted at D4, (iv) conf 75-79 tier gross-negative at D0 — if those four are the only walls, the structural-ceiling conclusion (DOGE SWING at 80+ quality structurally supplies <2/day) goes to the operator WITH NUMBERS and no bar is lowered; (c) netR or PF below the D6 baseline -> trigger-drop REFUTED on this cell (second refutation after D8 on ETH), rule reverted to triple-AND with this evidence, trigger stays required permanently; (d) rolling-8h >12 -> VOID regardless. Tolerance: bands directional; any bar outside its band gets BOTH numbers recorded, nothing re-fitted same round. | **RAN 2026-10-25 12:50-13:13** (log: data/reports/doge_dev_D7_2026_10_25.log). **RULE (c) FIRED — trigger-drop REFUTED on this cell; rule REVERTED to the triple-AND (both lockstep copies restored with the refutation recorded in-code; tests: test_swing_d7_refuted_vm_still_blocked pins vm->WATCH; 30/30 green, py_compile OK on all four edited files, syntax_verify 336 clean).** Actual vs bands: **n=240** (band 95-135 — supply far higher than the band), **freq 2.81/day** (band 1.1-1.6 — FIRST crossing of the 2.0 floor), funnel watch_unconfirmed 3073 -> 2553 (-520, inside the registered 2500-2800 band), **verdict_execute_grade 139 -> 1227** (band 160-260 — missed by 5x; recorded, not fitted: grading itself, not only watch-exit, was trigger-gated), blocked_in_position 366 -> 1153, **open_refused_daily_cap 35 — the 5% daily cap fired for the FIRST TIME ever**. Quality collapsed: **netR -0.0451 FAIL** (D6 +0.3033), **P 0.7697 FAIL**, **PF 0.9029 FAIL** (D6 1.3424), **DD 32.5% FAIL**, WR 29.2% (D6 38.9%), net PnL -3.4640 (-13.86%), loss streak 24, **gross NEGATIVE -0.3845** — the printed fee share -795.9% is SPURIOUS (meaningless with negative gross, same trap as D3, NOT a pass). Marginal decomposition: 168 extra trades = about -7.26 = **-0.13R gross per marginal trade, marginal WR 25% vs core 38.9%** — D8's volume+mtf positive prior (+0.235R, n=52) does NOT transport to DOGE SWING's vm population. Per the registered rule (c): reverted, trigger stays required permanently, no re-fit, frequency conclusion reported below. |

## Measurement: supply-chain diagnostic (2026-10-25, between D5 and D6)

Not a hypothesis round — an offline READ-ONLY walk (`tools/doge_chain_diag.py`) of the REAL decision path over the DEV slice only (123131 candles, holdout never loaded), under D2's registered env (conf>=80, rest p=1.0, TP maker), with production's own higher-timeframe summaries (`tools/diagnosis_context`, so the mtf bit is measured and not pinned False). Consumes no engine round; changes no code the engine runs.

Smoke config: stride 20, 6152 ticks, 0 errors, 1510s. **Cross-check: sampled candidate_valid x stride = 3100 vs the engine's 3235 (-4.2%, inside sampling distance) — the walk replays the engine's decision layer.**

Findings (155 candidate-valid ticks sampled):
- **146 (94.2%) are blocked at the CONFIRMATION tap alone** (`verdict_watch_unconfirmed`); **89 of those at conf>=80**. Confluence conflict/count, tp-floor and fee-wall NEVER fire first on a valid tick (they kill candidates before validity — they live in bucket 0, where causes are not attributed). ADMISSION_READY (valid + grade + all bits + conf>=80) = 4, conf 83-86.
- Bit patterns on the 146 blocked (t=trigger, v=volume, m=mtf): **m-only 105 (72%; 69 at conf>=80), vm 28 (19%; 14 at >=80), tm 13 (9%; 6 at >=80)**. ZERO ticks with trigger+volume but missing mtf; ZERO trigger-only or volume-only.
- Reading: **MTF is set on 100% of blocked ticks — it is NOT the scarce bit. TRIGGER is missing on 91%, VOLUME on 81%.** The 105 m-only and 13 tm ticks are exactly the two populations D8 REFUTED (mtf-only -0.017R; volume-less). The 28 vm ticks (x20 ~ 560 engine ticks, ~280 at conf>=80) are the volume-confirmed population D8 measured POSITIVE (+0.235R, n=52) — the only loosening with a positive prior, and **drop-TRIGGER (keep volume AND mtf) is the only rule that admits it while excluding both refuted populations**.
- Limits recorded, not fitted: n=155 valid (shares +/-4pp at 95%); offline bits do NOT separate tier-passed-unconfirmed from watch-tier-unconfirmed (edge/quality/risk are not stamped in confirmations) — only an engine run measures how much of the vm pool is tier-passed; bucket 0 does not attribute causes.
- Consequence for the loop: **D6 closes the fee bar** (stop-leg repricing, exact arithmetic off the D2-repro ledger); **D7 tests the one confirmation loosening with a positive prior** (drop TRIGGER, keep volume AND mtf), registered directionally because supply AND quality are engine-measured. Evidence: data/reports/doge_chain_diag_smoke.json (+ .log). |

## Structural ceiling on frequency — conclusion for the operator (2026-10-25)

D7's registered rule (b) pre-stated: if the four supply walls are the only walls, this conclusion goes to the operator WITH NUMBERS and no bar is lowered. **All supply levers are now measured, and every one that raises frequency carries negative expectancy on this tape:**

| Supply lever | Round | Measured result |
|---|---|---|
| confidence 75-79 tier | D0 | gross-NEGATIVE -0.21R (n=31) before any costs |
| roster breadth (Donchian+ADX re-enabled) | D4 | netR halved 0.2756 -> 0.1397, fee share worse; rule (b) fired |
| managed exits (shorter holds, faster slot turnover) | D5 | gross/trade collapsed 5.6x, PF 0.879, fee share 153%; rule fired |
| trigger-drop (the vm population) | D7 | freq 2.81 but marginal -0.13R gross, PF 0.903, DD 32.5%; rule (c) fired |
| m-only confirmation pool (~2100 ticks) | (not opened) | D8's mtf-only -0.017R prior, reinforced by D7's vm-negative result |
| confluence count / conflict gates | (not opened) | the documented single-indicator 12-22% WR baseline; opening = relitigating an approved gate |

**Ceiling arithmetic at the D6 baseline:** verdict_execute_grade 139 / 85.5 days = 1.63 grade-bearing signals/day; even at perfect fill conversion that is <1.7/day, and D6 fills 72 = 0.84/day. Reaching the 2.0/day floor needs >=171 fills (=171 grades at perfect conversion, ~330 at D6's observed 52%) — i.e. grade supply must roughly DOUBLE, and every measured way to double it traded away expectancy, PF, or drawdown. Raising slots above 2 only converts the existing 139 (ceiling ~1.6/day, still short) while stacking concurrent risk.

**Cell state: D6 = 5/6 bars (netR +0.3033, P 0.1196, PF 1.3424, fee share 20.3%, DD 14.8%) with bar 4 open at 0.84/day.** Per section 6 a freeze requires ALL bars. The exception decision belongs to the operator — options: (1) NOT READY for the freq>=2.0 cell as specified, parked with numbers (procedure default); (2) operator grants an explicit written freq-bar exception for D6 so it proceeds to the ONE-SHOT holdout as evidence (an operator-approved deviation, explicitly not a passing cell); (3) continue D8-D14 — NOT recommended without new evidence, since the remaining ideas all sit on the measured-negative rows above. Whatever the operator chooses gets recorded here before any holdout run.

### OPERATOR DECISION — recorded 2026-10-25 13:36, BEFORE any holdout run

**Option (2): the operator grants an explicit written FREQUENCY-BAR EXCEPTION to the D6 candidate; holdout is authorized.** Answer given verbatim in the session: "Run holdout under a written freq exception".

- Scope of the exception: bar 4 (freq >= 2.0/day) ONLY, for the
  ONE-SHOT holdout run and its evidence. Bars 1, 2, 3, 5, 6, 7 stay
  in force unchanged on the holdout window.
- Frozen candidate = D6 exactly: code = current tree (D7's rule
  reverted to the triple-AND, i.e. identical to D6's code) + the
  D6 stop-leg knob; config = config/strategy_config.py as-is (D4
  retirement in place); env = AEGIS_MIN_ENTRY_CONFIDENCE=80,
  AEGIS_BACKTEST_ENTRY_LEG=rest, AEGIS_MAKER_FILL_PROBABILITY=1.0,
  AEGIS_TP_EXIT_LEG=maker, AEGIS_SL_EXIT_LEG=maker; balance $25;
  slots 2; daily cap 5%.
- The exception does NOT make the cell pass: a holdout that clears
  bars 1/2/3/5/6/7 is reported as **holdout evidence under an
  operator freq exception**, never as a 6/6 cell, and it does not by
  itself authorize live trading (paper-trade + operator pack remain
  in front of it).
- Holdout window (locked, untouched): time >= 2026-09-16T00:00Z,
  56,547 candles at freeze time (grows only by backfill, never by
  tuning). Loaded ONLY by the holdout runner, only once.

## HOLDOUT — ONE SHOT, frozen D6 under the operator exception (2026-10-25 14:35-14:46)

Run: `tools.doge_holdout_eval` (log: data/reports/doge_holdout_2026_10_25.log, checkpoint doge_holdout_last_run.json). 56,664 candles / 39.4 days, dev never loaded (header prints both counts), frozen env verified in the header (conf80, rest p=1.0, tp-exit maker, sl-exit maker, $25).

| metric | dev D6 | HOLDOUT | bar |
|---|---|---|---|
| n / freq | 72 / 0.84 | 41 / 1.04 (exception observed) | bar 4 waived |
| netR | +0.3033 | **-0.0366** | FAIL (>0) |
| P(exp<=0) | 0.1196 | **0.5709** | FAIL (<=0.20) |
| PF | 1.3424 | **0.9494** | FAIL (>=1.15) |
| fee share | 20.3% | **261.5%** (fees 0.5757 vs gross 0.2201) | FAIL (<=25%) |
| WR | 38.9% | 29.3% | - |
| net PnL | +3.7966 (+15.19%) | -0.3551 (-1.42%) | - |
| DD | 14.8% | 12.9% | PASS (<=20%) |
| 95% CI lower | -0.0334 | -0.1135 | - |
| rolling 8h | 5 | 4 | no void |

**VERDICT (pre-registered): MISS — the dev edge did not transfer. NO retuning follows; the tail is spent.** DECISION: **DOGE SWING = NOT READY**, recorded per section 6 and the meta-procedure's "make a decision, including not ready". The operator's freq exception was tested and did not rescue the cell: even with bar 4 waived, bars 1/2/3 failed on unseen data. Re-open only on FRESH FORWARD data (or a new registered hypothesis evaluated on data that did not exist at design time). The D0-D7 dev record above stands as the documented attempt; nothing in the live path changes (LIVE_ALLOWED stays False; DOGE stays out of the funding roster's tradable set).

## REPAIR LOOP — operator directive 2026-10-26 + D8 registration

**Operator directive (2026-10-26):** the 2.0/day frequency benchmark is ON HOLD campaign-wide (docs/CAMPAIGN_STATUS_2026_10_25.md §0); every OTHER failing bar must be repaired and retested under this procedure until the cell is up to mark. The holdout above is spent and can never validate anything again — per the standing re-open rule, a repaired candidate is validated ONLY on fresh forward data (paper-logged, step 9). Dev-window rounds below are development; the freeze decision still requires all scored bars on dev.

### Transfer diagnosis (offline, 2026-10-26; data/reports/doge_transfer_diag.py + repair_gate_arithmetic.py)

- **Reproduction first (step 2):** D6 re-run on the dev slice reproduced the registered row EXACTLY (n=72, netR +0.3033, P 0.1196, PF 1.3424, share 20.3%, DD 14.8%, WR 38.9%, CI -0.0334; log data/reports/doge_dev_D6repro_2026_10_26.log) — the ledger lost to D7's overwrite is recovered, determinism gate PASS.
- **What broke on the holdout:** payoff structure IDENTICAL (+2.500R/+2.500R avg win, -1.000R avg loss in both windows); only WR moved: **38.9% -> 29.3% against a 28.6% breakeven** — the holdout landed at breakeven and fees (0.5757 on gross 0.2201) did the rest. Holdout window modestly harsher (daily vol 3.5% vs 3.0%, three days < -5% vs one), not a different regime class.
- **Session attribution is NOT stable on this cell (measured, both windows):** dev ASIA n=19 WR 42.1% sumR +9.00 vs holdout ASIA n=11 WR 9.1% sumR -7.50 — the best dev tier became the worst holdout tier; dev LNY +7.50 -> holdout -1.00. A session gate chosen from either window is post-hoc fitting: excl_ASIA subset on dev FAILS the P bar outright (0.2141 > 0.20) — **session gates REFUTED as a repair on this cell by its own arithmetic** (XRP's gate stays XRP's result; it does not transport here).
- **The confidence tier IS stable across both windows:** dev 85+ tier n=19 meanR +1.211 vs 80-84 n=53 meanR +0.057 (78% of gross edge in 26% of trades); holdout 85+ n=8 meanR +0.313, pnl +0.2794 POSITIVE while 80-84 n=33 meanR -0.045, pnl -0.6345 NEGATIVE. The 80-84 tier is exactly the population that failed to transfer; the 85+ tier passed in BOTH windows. Same lever class the loop already validated twice (D1 conf80 gates on DOGE and XRP) — tightening admission, nothing else.
- Walk validation gate: full-ledger recomputation reproduces D6's registered numbers to the digit (netR/PF/share/WR/DD/P all within 0.002/0.01/0.5pp) — the walk may therefore price subsets (XRP D5/D6 method).

### D8 — registered 2026-10-26, BEFORE the run

**Hypothesis:** the 80-84 confidence tier is the transfer-fragile population (flat in dev, negative in holdout); raising the gate to conf>=85 keeps the population that measured positive in BOTH windows. Market condition claimed: DOGE SWING's edge lives in high-conviction Order Block setups; marginal-conviction setups pay the spread out of a 2.5R target and were the first to decay when the window got harder.

**One knob:** AEGIS_MIN_ENTRY_CONFIDENCE=85 ADDED to D6's exact env (rest, p=1.0, tp-exit maker, sl-exit maker, legacy risk, 2 slots, 5% daily cap). Nothing else changes.

**Pre-registered bands (validated walk on the recovered D6 ledger; script data/reports/repair_gate_arithmetic.py):** subset n=19, **netR +1.1546, PF 3.8192, share 4.5%, P(exp<=0) 0.0028, DD 4.2% closed-chain, WR 63.2%, rolling-8h 3, CI lower +0.0763 (the only candidate with a POSITIVE CI lower).** Bands: **n 19-35** (freed-slot drift can only ADD conf>=85 admits — XRP D1 measured +10.6% drift on a looser gate; band generous because this gate is tight); **netR >= +0.50** (bar >0; even XRP-D1-scale adverse drift leaves ~+0.6); **PF >= 2.0** (bar 1.15); **share <= 10%** (bar 25%); **P <= 0.15** (bar 0.20); **DD <= 15%** closed-chain, engine expected within +3pp (bar 20%); WR 50-70% reported; freq OBSERVED only (on hold per §0 — expected ~0.2/day, NOT scored); rolling-8h >12 VOID; landmine in force (n>=20 required for the -0.15R landmine bar to be scoreable — if n<20 the landmine is reported unscoreable and the cell cannot freeze on this round).

**Decision rules registered NOW:** (a) all scored bands hold -> **ALL SCORED BARS PASS on dev -> FREEZE the conf85 candidate** -> validation = fresh forward paper-logging (the spent holdout can never score it; freeze config + forward protocol registered at freeze time); (b) any band misses -> BOTH numbers recorded, mechanism named, NO re-fit same round; (c) n outside [19, 35] -> coupling larger than modeled: dump the funnel (gate_low_confidence count must appear) and STOP before any further lever; (d) rolling-8h >12 -> VOID regardless.

**RESULT — RAN 2026-10-26 17:16-17:38 (log: data/reports/doge_dev_D8_2026_10_26.log, checkpoint doge_dev_last_run.json): EVERY REGISTERED BAND HELD -> decision rule (a): ALL SIX SCORED BARS PASS (freq 0.27/day printed FAIL by the harness's legacy floor but is NOT SCORED per CAMPAIGN_STATUS §0).** Actual vs bands: **n=23 IN [19,35]** (subset 19 +4 freed-slot admits, the drift direction modeled), **netR +0.7732 PASS** (band >= +0.50; subset +1.1546 diluted by admits, still 2.5x the D6 baseline of +0.3033), **PF 2.3061 PASS** (band >= 2.0), **share 6.9% PASS** (band <= 10%), **P 0.0282 PASS** (band <= 0.15), **DD 6.0% PASS** (band <= 15% closed-chain), WR 52.2% (band 50-70 IN), net PnL +3.4710 (+13.88%) on $25, fees 0.2587 / gross 3.7443, CI lower -0.0055 (band did not score CI -- P is the scored uncertainty bar and it passed), rolling-8h 3 (no void), landmine scoreable (n=23 >= 20, PASS in the criteria block), loss streak 6 (D6's was 11). Funnel: **open_refused_low_confidence 2973** (D6 1335 -- the gate fires exactly as the admission hypothesis claims), **verdict_execute_grade 139 IDENTICAL to D6** (confirmations untouched, one-knob claim holds), approved_blocked_in_position 92 (D6 366). **Freq observed 0.27/day** (subset predicted 0.22; on hold, not scored). **FREEZE per rule (a): the conf85 candidate is frozen (env = D6's exact config + AEGIS_MIN_ENTRY_CONFIDENCE=85); validation = the fresh forward window registered below -- the spent holdout can never score it.**

## FORWARD WINDOW — fresh out-of-sample validation (registered 2026-10-26 15:45 UTC, BEFORE any of it is read back)

**Context.** Both earlier windows are spent: the dev slice designed
the candidate (D0-D8) and the one-shot holdout MISSED it (netR
-0.0366, P 0.5709, PF 0.9494, share 261.5% — recorded in the HOLDOUT
section above; no retuning followed). Per the standing re-open rule a
repaired candidate may be validated **only on fresh forward data**
(paper-logged, step 9). This section registers that window now, while
it is still empty.

**Boundary (LOCKED):** candles with **time >= 2026-10-26T16:00 UTC**
form the new out-of-sample window. Everything before it — archives,
exports, the D6 ledger, the D6 holdout tail, D8's own dev numbers —
is spent and may never enter an evaluation. The boundary may not be
moved.

**Collection (verified running at registration):** scheduled task
`AEGIS_CandleBackfill`, hourly, extends DOGEUSD archives — observed
tails at registration (2026-10-26 15:40 UTC): 1m 14:56 UTC, 5m 14:50
UTC. The raw material of the window accrues whether or not any
evaluation runs.

**Evidence channel (what makes the window count):** forward
paper-logging of the **frozen D8 configuration** — D6's exact env
plus AEGIS_MIN_ENTRY_CONFIDENCE=85 (entry=rest p=1.0, tp-exit maker,
sl-exit maker, legacy risk, slots 2, 5% daily cap, capital reference
$25) — against each new candle as it arrives, appending signal
decisions with their verdicts. Paper-signal logging is the
procedure's own "fresh unseen data" mechanism (step 9); candles alone
are only inventory. **No parameter of the frozen config may be
touched while the window accrues — a touched config invalidates the
window it later scores.**

**Evaluation rule (registered BEFORE accrual):** earliest evaluation
at **>= 30 forward signals with >= 30 closed-paper outcomes**; then
the **same scored bars** as the procedure (expectancy > 0 with
P(exp<=0) <= 0.20, PF >= 1.15, fee share <= 25%, DD <= 20%, landmine
n>=20, rolling-8h void >12), evaluated ONCE on the window as it
stands at that moment, one shot. **Bar 4 (freq >= 2.0/day) stays ON
HOLD per CAMPAIGN_STATUS §0 and is observed, not scored.** PASS ->
evidence for the paper-trade step under operator review; MISS -> both
numbers recorded, re-open only on a later fresh window. Between now
and then the cell stays out of live trading.

**Earliest realistic date:** D8 measured 0.27/day on dev — 30
outcomes is ~111 days of accrual, i.e. **not before mid-February
2027**, and later, never earlier, if the conf85 supply runs thinner
on forward data. The rate is reported as it accrues; it may not be
raised by touching admission.

**How the channel runs (established 2026-10-26; same runner as
ETH's):**

```
python -X utf8 -m tools.forward_accrual --cell doge
```

Frozen env assigned (not setdefault) before any engine import — D8's
exact config, with AEGIS_MAX_RISK_PER_TRADE and
AEGIS_SESSION_ALLOWLIST explicitly REMOVED so nothing leaks in from a
parent shell. Only `time >= 2026-10-26T16:00 UTC` is ever loaded; the
header prints both counts. Closed outcomes upsert into
`data/reports/forward_doge_trades.jsonl` keyed by (signal_id,
opened_at); the pass is idempotent (deterministic replay), refuses to
start when another engine holds the machine lock (exit 3), and prints
no metrics and no pass/fail marks below the 30-outcome threshold.
**Cadence: the scheduled task `AEGIS_ForwardAccrual` runs it HOURLY
at :25 (registered in docs/SCHEDULED_TASKS.md, 2026-10-26,
operator-approved), plus one immediate pass before the one-shot.**
>= 30 outcomes prints THRESHOLD MET and stops short of a verdict.
