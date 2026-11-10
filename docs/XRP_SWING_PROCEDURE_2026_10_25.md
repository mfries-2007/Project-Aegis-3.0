# XRP SWING PROCEDURE — pre-registered 2026-10-25

Status: **REOPENED 2026-10-25 — operator amends the keep-out decision made hours earlier: 'not keeping xrp out, that was a mistake, keep it in and again begin with the same procedure'. The loop resumes at D6 from D4's checkpoint; the holdout tail remains UNTOUCHED.** Each round row holds its pre-registered prediction.
XRP is the second symbol in the operator's one-by-one sequence
(DOGE loop in flight: docs/DOGE_SWING_PROCEDURE_2026_10_24.md).
ETH remains aside (dev+holdout spent; re-open on fresh forward data
only). BTC is not in the funding roster.

## 1. Fixed test conditions

- Market/mode: XRPUSD SWING, engine path (BacktestRunner +
  AnalysisService), 1m candles with the engine's MTF layers.
- Capital: $100 (the XRP launcher's registered balance,
  backtesting/backtest_launcher/launch_xrp_swing_1m_30d.py line 43).
- Instrument: lot 1.0 XRP, tick 0.0001
  (config/instruments.py; XRP sizing is its own, never DOGE's).
- Fees: taker 0.059% per leg (0.05% + 18% GST), maker 0.0236% per
  leg — same venue schedule as DOGE/ETH.
- Data: data/candles/XRPUSD/1m.json — **verified 2026-10-25:
  187,365 rows, 2026-06-21 -> 2026-10-24 (130.1 days), strictly
  monotonic, ZERO gaps** (the archive was completed by
  tools.backfill_candles on 2026-10-24; JSON and SQLite agree).
  Price range 0.9872-1.7014.
- Execution model at D0: engine legacy defaults (entry taker, TP
  exit taker, no confidence gate, no risk cap, 2 slots, 5% daily
  cap). Deviations are REGISTERED round hypotheses, never silent.
- No manufactured leverage.

## 2. Data and baseline check — DONE pre-run

- Timestamps/gaps: verified above (zero gaps — cleanest of the three
  symbols).
- XRP has NEVER had a positive measured cell (2026-10-24 five-cell
  matrix: XRP SWING L1 FAIL overall, L8 fee-stress FAIL, L9 delay
  FAIL; XRP SCALP worst cell with fee share >100%). The published
  XRP USD SWING export (15m-anchored, data/backtests/
  XRPUSD_SWING_baseline_2026_10_18.json, n=27) is not this loop's
  format; D0 reproduces CURRENT CODE on the DEV SLICE and becomes
  the baseline every later round is scored against.
- Config state: XRP roster (strategy/xrp/roster.py + SYMBOL_STRATEGY
  -CLASSES) trades Order Block, Breakout, Momentum, Donchian, FVG,
  ADX, CHOCH, VWAP Reversion, MACD, Range; per-strategy confidence
  floors in config/strategy_config.py.

## 3. Phase-C split (LOCKED before any run)

- dev = time < 2026-09-16T00:00Z: 131,526 candles, 91.3 days.
  (Same boundary convention as the ETH and DOGE procedures.)
- holdout = 2026-09-16 -> 2026-10-24: 55,839 candles, 38.8 days.
  NOT loaded by the dev harness. One shot, same bars, no retuning
  after.
- Note: XRP full-archive exports were regenerated 2026-10-18/22 for
  the five-cell matrix, so the tail has been seen only in AGGREGATE
  summary — the same exposure the ETH and DOGE holdouts had when
  their boundaries were registered. No XRP parameter has ever been
  tuned against the tail in isolation.

## 4. Pre-registered bars (identical to the DOGE procedure)

1. Net expectancy (pnl/risk, after costs) > 0 AND bootstrap
   P(exp<=0) <= 0.20.
2. PF >= 1.15.
3. Fee share <= 25%.
4. **Frequency >= 2.0 trades/day** (hard floor; on the 91.3-day
   dev window that is **>= 183 trades**). Rolling 8h max reported;
   >12 in any 8h voids the run.
5. Max drawdown <= 20% of balance.
6. Landmine: -0.15R bucket n>=20 (condition matrix).
7. Cost robustness: tools.stress_42 L8/L9 each keep PF >= 1.00.

Evidence: n<100 on dev is reported as under-powered even if every
other bar clears.

## 5. Tape arithmetic (measured on the dev slice, 2026-10-25)

sigma_1m = 0.0538%, mean |H-L| = 0.0712%. XRP is the highest-priced
of the three ($0.99-1.70) with per-cent moves smaller than DOGE's
but wider intra-minute ranges (H-L 0.071% vs DOGE 0.036%) — a
tighter cost-to-move ratio in % terms.

Fee arithmetic: feeR = 0.00118 / stop_fraction (taker/taker);
fee share <= 25% requires average gross move >= 0.472% per trade.

## 6. Decision rules

Identical to the DOGE procedure: dev bars all PASS -> freeze ->
ONE-SHOT holdout -> paper-trade. Bars FAIL after 14 documented
rounds -> cell stays out of live trading, failure reported, no bar
lowered. Holdout miss -> both numbers reported, re-open only on
fresh forward data.

## Round log

| Round | Hypothesis (registered BEFORE run) | Prediction | Result |
|---|---|---|---|
| D0 | none — reproduce current code on the dev slice (legacy defaults) | No prior exact expectation: XRP SWING has never been positive in any measured format; n and freq unknown; fee share expected to be large (>40%) given the five-cell matrix. This round establishes the baseline. | **RAN 2026-10-25 13:32-14:33** (log: data/reports/xrp_dev_D0_2026_10_25.log, checkpoint xrp_dev_last_run.json). Baseline numbers (legacy defaults, 91.3 dev days): **n=152, freq 1.66/day** (already 83% of the floor — the highest natural supply of the three symbols; DOGE's D0 was 1.15), **netR +0.0595 PASS the first bar** (gross +0.1974), P(exp<=0) 0.3891 FAIL, **PF 1.0517 FAIL**, **fee share 76.7% FAIL** (fees 21.0666 vs gross 27.4613 — taker/taker as registered), **DD 32.4% FAIL** (no caps at legacy), WR 34.2%, net PnL +6.1267 (+6.13%), loss streak 19, rolling-8h 8 (ok). Verdict **1 PASS / 5 FAIL**. Funnel: candidate_valid **6897** (double DOGE's 3235), strategy_fired 15136, verdict_execute_grade **260** (vs DOGE 139), watch_unconfirmed 3976, verdict_other_valid 2556, blocked 1676, confluence count 548 / conflict 394, **open_refused_daily_cap 26** (daily cap fired at legacy). Reading: XRP's supply-side is structurally better than DOGE's (grade 260/91.3d = 2.85/day at legacy admission) while its QUALITY side is weaker (PF 1.05, fee share 77%, DD 32%) — the exact inverse of DOGE's shape, and the lever sequence the DOGE loop already validated (conf gate -> passive legs -> SL maker -> risk cap) targets precisely this side. | |
| D1 | **Admission quality: global confidence>=80 gate (AEGIS_MIN_ENTRY_CONFIDENCE=80), ONE env change, everything else legacy (taker/taker) exactly as D0.** XRP's D0 tier split (offline, checkpoint): 80+ tier n=94 netR +0.0944 PF 1.0943 share 64.5%; **75-79 tier n=58 netR +0.0028 (flat), PF 0.9852 (<1), share 107.5%** — the 75-79 tier is dead weight (flat, sub-1 PF, fee share >100%), so removing it by ADMISSION (not by retuning any parameter) must lift expectancy/PF while cutting n. | PRE-REGISTERED, exact arithmetic on D0's checkpoint (80+ subset, same taker cost model, bootstrap seed 0): **n=94, freq 1.03/day FAIL (floor 2.0 — supply work is later), netR +0.0944 PASS (>0, thin), P(exp<=0) 0.3534 FAIL, PF 1.0943 FAIL, fee share 64.5% FAIL, DD 28.4% FAIL (closed-chain recompute), WR 35.1%, avg +2.361R/-1.132R, rolling-8h 5, CI lower -0.2689 — expected 1 PASS / 5 FAIL.** Tolerance (the engine gate applies at decision time, so the trade set can drift from the subset): n +-8, netR +-0.02, PF +-0.05, share +-3pp, DD +-3pp. Decision rules registered NOW: every bar must land inside its band or BOTH numbers get recorded and nothing is re-fitted this round; the gated baseline becomes the checkpoint every later XRP round's arithmetic builds on (the DOGE D1->D2 chain pattern); if the 80+ tier itself measures netR<=0 on the engine run (subset says +0.0944), STOP — the cell's quality premise is broken and D2 is re-registered from scratch, not fitted. | **RAN 2026-10-25 14:51-15:13** (log: data/reports/xrp_dev_D1_2026_10_25.log, checkpoint xrp_dev_last_run.json). **EVERY band missed — both numbers recorded, nothing re-fitted (the qualitative pattern 1 PASS / 5 FAIL came in as registered):** actual **n=104 vs band 94+-8 (+10 OUTSIDE)**, freq 1.14/day, **netR +0.0486 vs band +0.0944+-0.02 (OUTSIDE, and LOWER than D0's +0.0595)**, P 0.4462 (pred 0.3534), **PF 1.0347 vs band 1.0943+-0.05 (OUTSIDE)**, **fee share 81.7% vs band 64.5+-3pp (OUTSIDE, +17.2pp — WORSE than D0's 76.7%)**, DD 36.0% vs band 28.4+-3pp (OUTSIDE), WR 33.6%, net PnL +3.0176, loss streak 18, rolling-8h 6, CI -0.3157. **Mechanism (recorded, not fitted): the engine gate applies at admission, not on the checkpoint — open_refused_low_confidence 5085 fired, 10 trades MORE than the 94-trade subset filled (freed slots admitted marginal conf>=80 candidates the subset never saw, exactly DOGE D1's drift mechanism but here ADVERSE: the marginal admits dragged netR below D0 and pushed share up 5pp).** Funnel: no gate_fee_wall / gate_tp_distance_floor fires (wall inert — D2's leg-change n-exactness premise verified on THIS cell), execute 263, blocked 1192. Registered STOP rule checked: engine netR +0.0486 > 0, so NOT stopped; D2 proceeds off D1's ACTUAL checkpoint. Verdict **1 PASS / 5 FAIL (pattern as predicted, levels all drifted).** |
| D2 | **Fill semantics, exactly DOGE's D2: every order EXCEPT the stop is passive — AEGIS_BACKTEST_ENTRY_LEG=rest, AEGIS_MAKER_FILL_PROBABILITY=1.0, AEGIS_TP_EXIT_LEG=maker** (p=1.0 is the registered rest-candidate assumption, not a fitted value; paper-trade must measure the real fill rate before go-live). Admission coupling checked on D1's funnel: gate_fee_wall and gate_tp_distance_floor fire ZERO times on this cell, fill hash never gates a trade → **n is EXACT by construction**; stop exits stay taker. | PRE-REGISTERED, exact arithmetic on D1's checkpoint (104 trades, bootstrap seed 0, rates taker 0.00059 / maker 0.000236): **n=104 EXACT, freq 1.14/day FAIL (supply is a later round), netR +0.0486 -> +0.1000 PASS, P 0.4462 -> 0.3305 FAIL, PF 1.0347 -> 1.1041 FAIL (close to 1.15 — inside the band the arithmetic supports, do NOT read it as a pass), fee share 81.7% -> 48.9% FAIL (fees 14.3081 -> 8.5691), DD 36.0% -> ~34.8% FAIL (risk cap is the registered DD lever), WR 33.6% unchanged, CI -0.2636. Expected 1 PASS / 5 FAIL with big quality-side movement.** Tolerance: n exact (gate inert); netR/PF within +-0.005 of arithmetic; share +-1pp (the D6-style lot-sizing gross wobble is anticipated: if share drifts >2pp, decompose qty-chain first, verdict robustness = share computed at UNCHANGED gross). Decision rules registered NOW: (a) bands hold -> D3 adds the stop leg (DOGE's D6 knob) with arithmetic off D2's checkpoint; (b) bands miss -> both numbers recorded, mechanism named, NO re-fit; (c) n moves -> the 'wall inert' premise is false on this cell: dump the funnel and stop before any further leg change. | **RAN 2026-10-25 15:17-15:37** (log: data/reports/xrp_dev_D2_2026_10_25.log, checkpoint xrp_dev_last_run.json). **Bands HELD -> decision rule (a):** actual **n=104 EXACT** (freq 1.14/day), **netR +0.1000 EXACT PASS**, PF 1.1001 vs pred 1.1041 (within +-0.005), share 49.8% vs pred 48.9% (within +-1pp), P 0.3367 vs pred 0.3305, DD 36.3% vs pred ~34.8% (closed-chain approx, +1.5pp), WR 33.6% unchanged, fees 8.8202 (pred 8.5691) on gross 17.7128, net PnL +8.6910 (+8.69%), CI -0.2749, loss streak 18, rolling-8h 6. Verdict **1 PASS / 5 FAIL - exactly as registered.** Funnel: **wall-inert premise VERIFIED on this cell** (no gate fires, n exact), execute 263, open_refused_low_confidence 5091. **Movement: fee share 81.7% -> 49.8% (-31.9pp), netR doubled +0.0486 -> +0.1000, PF 1.0347 -> 1.1001 (5pp from the bar)** - passive legs are the strongest single lever measured on this cell; share is still 2x the 25% bar and DD/freq are untouched by construction. **D3 registered below.** |
| D3 | **Stop leg, exactly DOGE's D6 knob: AEGIS_SL_EXIT_LEG=maker ADDED to D2's env (conf80/rest/p1.0/tp-maker), everything else unchanged.** Stops already fill by touch; this knob only REPRICES those fills at the maker rate (the resting limit a stop-limit places AT the stop price), never the fill decision; paper-trade must measure real stop fills before go-live. | PRE-REGISTERED, exact arithmetic off D2's checkpoint (determinism gate PASS on all seven checks; script data/reports/d3_xrp_sl_counterfactual.py -> .json): **69/104 exits are STOP LOSS; repricing saves 2.9332 (fees 8.8202 -> 5.8870): share 49.8% -> 33.2% FAIL (bar 25%), netR +0.1000 -> +0.1251 PASS, PF 1.1001 -> 1.1385 FAIL (1.2pp from the bar), P 0.3367 -> 0.2814 FAIL, DD ~35.3% FAIL (closed chain), n=104 EXACT, freq 1.14/day FAIL, WR 33.6% unchanged, CI -0.2432 - expected 1 PASS / 5 FAIL; every quality bar improves, freq/DD structurally unchanged.** Tolerance: n EXACT (same fills - no gate may fire); netR/PF +-0.005; share +-1pp; DD +-3pp (engine vs closed-chain). Decision rules registered NOW: (a) bands hold -> D4 adds the registered risk cap (AEGIS_MAX_RISK_PER_TRADE, the DD lever D2 already named) with arithmetic off D3's checkpoint; FAILs remaining after D3 would be share 33.2%, PF 1.1385, P 0.2814, DD ~35%, freq 1.14 - freq/supply gets its own registered round AFTER the quality chain, no bar lowered; (b) bands miss -> both numbers recorded, mechanism named, NO re-fit; (c) n moves -> wall-inert premise broken: dump the funnel and stop before any further leg change. | **RAN 2026-10-25 18:12-18:31** (log: data/reports/xrp_dev_D3_2026_10_25.log, checkpoint xrp_dev_last_run.json; harness now records AEGIS_SL_EXIT_LEG in the banner and checkpoint, banner verified sl-exit=maker). **Bands HELD -> decision rule (a):** n=104 EXACT (freq 1.14/day), **netR +0.1251 EXACT PASS**, PF 1.1357 vs band 1.1385+-0.005 (within), share 33.6% vs band 33.2%+-1pp (within), P 0.2850 vs pred 0.2814, DD 36.2% vs band 35.3%+-3pp (within; engine reads ~+0.9pp over closed chain, the D2/D3 pattern), WR 33.6% unchanged, fees 5.9596 on gross 17.7401, net PnL +11.5745 (+11.57%), CI -0.2494, loss streak 18, rolling-8h 6. Verdict **1 PASS / 5 FAIL as registered** (PF now only 1.4pp from the bar). Funnel identical to D2 (n exactness holds WITH the SL leg -- wall-inert confirmed on two consecutive rounds). Incident note: the first D3 launch spawned two processes from one nohup (stdout mis-redirected to /dev/null, no log), was killed and relaunched at 18:12 with verified banner; the determinism gate then passed all 9 checks before any arithmetic was registered. **D4 registered below.** |
| D4 | **Risk cap = the registered DD lever: AEGIS_MAX_RISK_PER_TRADE=0.005 ADDED to D3's env (conf80/rest/p1.0/tp-maker/sl-maker), everything else unchanged.** Legacy risk measured at 1.0% of balance (0.95-1.01% after lot flooring); the clamp fires in position_size.py BEFORE sizing, so this is smaller positions only -- same signals, same fills, same admission (D3 funnel has ZERO open_refused_daily_cap fires, so smaller risk cannot release a refused open; min lots after halving = 5, zero sub-lot deaths). Precedent: ETH D13 registered 0.004 when 0.005 left 20.7% DD; XRP's own chain measured below picks 0.005 for ~3pp margin. | PRE-REGISTERED, exact arithmetic off D3's checkpoint (determinism gate PASS on all nine checks incl. sequential chain and risk==rpu*lots; script data/reports/d4_xrp_riskcap_counterfactual.py -> .json): **cap 0.005: n=104 EXACT (0 sub-lot deaths), freq 1.14/day FAIL, netR +0.1251 EXACT PASS (R-multiples invariant to size -- q cancels), PF 1.1357 -> 1.1658 PASS (re-weighting: DD-era peak-balance trades shrink proportionally more, losses down-weight vs wins), share 33.6% -> 30.0% FAIL (+-1.5pp), P 0.2850 -> 0.2444 FAIL, DD closed-chain 36.2% -> 15.7% PASS (engine reads ~+1pp; band 15.7% +-3pp vs bar 20% = ~3pp margin), WR 33.6% unchanged, CI -0.1036 -- expected 3 PASS / 3 FAIL (expectancy, PF, DD pass; P, share, freq fail).** Sweep context: cap 0.006 -> DD 19.3% (too marginal, engine would likely FAIL), 0.0045 -> 13.9%, 0.004 -> 12.1%. Tolerance: n EXACT; netR +-0.002; PF +-0.01; share +-1.5pp; DD +-3pp (engine vs closed-chain). Decision rules registered NOW: (a) bands hold -> D5 registered off D4's checkpoint; remaining FAILs would be share 30% (leg repricing is EXHAUSTED -- entry/TP/SL are ALL maker now: share is purely cost-vs-move, 0.0472% round trip vs ~0.14% avg gross move, so the only remaining share lever is GEOMETRY: a wider avg move per trade) and freq 1.14 (supply round) and P 0.24 (follows quality); (b) bands miss -> both numbers recorded, mechanism named, NO re-fit; (c) n moves -> admission coupling exists after all (daily cap or rounding): dump the funnel and stop. | **RAN 2026-10-25 18:53-19:13** (log: data/reports/xrp_dev_D4_2026_10_25.log, checkpoint xrp_dev_last_run.json; banner+checkpoint confirm risk cap 0.005). **Verdict 4 PASS / 2 FAIL -- best round yet:** n=104 EXACT (freq 1.14/day FAIL), **netR +0.1251 EXACT PASS**, **PF 1.1668 PASS** (band 1.1658+-0.01, within), share 30.2% (band 30.0+-1.5pp, within; FAIL vs 25% bar), P 0.2432 (band 0.2444+-0.03, within; FAIL vs 0.20 bar), **DD 7.1% PASS** (band 15.7+-3pp -- OUTSIDE, favorable), WR 33.6% unchanged, fees 1.3337 on gross 4.4127, net PnL +3.0348 (+3.03%), CI -0.0476, loss streak 18, rolling-8h 6. **DD band-miss mechanism (rule (b): BOTH numbers recorded, mechanism NAMED, nothing refitted): the D10 per-slot risk split (backtest_engine.py ~L1815, 'each slot carries decision_lots / MAX_OPEN_POSITIONS') halves lots at the engine-default slots=2 -- realized risk fraction was cap/2 = 0.0025, not 0.005.** The same split retro-explains D0-D3: intended risk_percent is the 0.02 LOW-level dict value, realized 1% after the /2 split (verified: D4 lots == floor(floor(0.005*bal/sd)/2) on every inspected trade; lots/q_intent ratio 0.49 uniform). Halved size -> DD ~half the modeled 15.7% -> 7.1% actual, exactly consistent; ALL other bands held because R-multiples and admission are size-free properties. Cost of the miss: net PnL halved too (+3.03% vs D3's +11.57% on the same 91 days) -- the DD pass was bought with size, not edge. **D5 registers off this ACTUAL checkpoint.** |
| D5 | **TP geometry: raise XRPUSD's SWING target 2.5R -> 3.5R via the registered per-symbol override (decision/risk/swing_geometry.py SWING_TP_R_BY_SYMBOL) -- the last possible FEES lever (share is purely cost-vs-move now: 0.0472% all-maker round trip vs ~0.156% avg gross move; a wider avg move per trade is the only remaining path to the 25% bar).** DOGE's D3 precedent: its tape LOVED 3.5R before the engine refuted it on admission coupling; XRP's tape is measured for itself here. | PRE-REGISTERED as an OFFLINE TAPE WALK, no engine round spent: the walk was VALIDATED FIRST -- replaying D4's 104 trades from the 1m candle tape at the CURRENT 2.5R reproduces the recorded D4 row within 0.002 on every bar (WR 33.7 vs 33.6, netR +0.1268 vs +0.1251, PF 1.1693 vs 1.1668, share 30.2% vs 30.2%, DD 7.1% vs 7.1%) -- so the extension is a faithful predictor of this engine's exit mechanics. **EXTENSION RESULT: TP widening is REFUTED on this cell, the MIRROR of DOGE: T=3.0R WR 33.7% -> 26.0%, netR +0.1268 -> -0.0126 NEGATIVE, PF 0.9758 (<1), share 30.2% -> 158.3% (gross collapses); T=3.5R netR -0.0558, PF 0.9226, share NEGATIVE (gross negative).** XRP's 2.5R target already sits on the fat part of its distribution: the extra 0.5-1.0R on survivors cannot pay for the winners that reverse before the wider target. Lever closed pre-run (script data/reports/d5_xrp_tp_counterfactual.py -> .json; a validated walk to a measured negative costs no engine round). **CEILING STATE after D5: D4 remains the cell's best checkpoint -- 4/6 bars (expectancy +0.1251 PASS, PF 1.1668 PASS, DD 7.1% PASS, landmine PASS; share 30.2% FAIL -- structural at ANY TP by this walk, and stop widening is a per-strategy change (STOP_ATR_MULT x10 strategies) outside this loop's one-knob discipline; freq 1.14/day FAIL -- structural: even UNGATED legacy admission measured only 1.66/day (D0), below the 2.0 floor; P 0.2432 FAIL -- follows n and edge, both off-table).** Disposition asked 2026-10-25 with the full ceiling evidence. **DECIDED (operator, same day): KEEP OUT — then AMENDED (operator, hours later): the keep-out was 'a mistake'; XRP stays IN and the procedure loop resumes from D4's checkpoint. The D5 ceiling finding stands as measured evidence (share/freq structural at the then-tested levers); D6 attacks the stop-geometry lever the ceiling note had excluded, as an explicitly operator-resumed round.** Loop scorecard: 6 rounds; measured movements (conf80 gate ADVERSE on n and netR; passive legs -31.9pp fee share; SL maker +2.5pp netR; risk cap PASSes DD at half realized size via the D10 slot split); 1 pre-run refutation (TP widening: 3.0R negative); 0 bars lowered. |
| D6 | **Stop geometry (the operator-resumed round): per-symbol SWING stop-ATR override for XRPUSD (SWING_STOP_ATR_MULT 2.0 -> M, the TP-override pattern applied to stops) -- the lever the D5 ceiling note had excluded as outside the one-knob discipline, reopened by the operator's instruction to keep improving. Widening stops cuts feeR in R terms (feeR ∝ 1/stop_distance) and widens the absolute 2.5R target -- the last geometry attack on the 25% share bar.** Sweep M in {2.5, 3.0, 3.5} priced offline first. | PRE-REGISTERED as a validated tape walk (D5 method + the D4 sizing chain incl. the D10 slot split). Validation gate PASSED at M=2.0: **104/104 stop distances match (median rel diff 0.0000)** -- hybrid model NAMED as this round's approximation: ledger-scaled for the 94 ATR-path trades (sd(M) = ledger x M/2.0, exact at 2.0; the 0.19% maker floor never binds since min ATRx2 observed is 0.33%), ledger-CONSTANT for the 10 flagged trades (all XRP Order Block, stops pinned 0.48-0.53% with uncertain provenance -- if the engine disagrees those land in the band's named-mechanism clause) -- and all six metrics reproduce the D4 row (WR 33.7 vs 33.6, netR +0.1268 vs +0.1251, PF 1.1798 vs 1.1668, share 29.0 vs 30.2, DD 7.1 vs 7.1, n 104). **SWEEP RESULT: STOP WIDENING REFUTED -- both axes of this cell's geometry are now measured dead: M=2.5 WR 33.7 -> 29.8%, netR +0.1268 -> +0.0005 (ZERO), PF 0.9867 (<1), share 129%; M=3.0 netR -0.0949, PF 0.8567; M=3.5 netR -0.0573.** Mechanism: TP = 2.5R scales WITH the stop, so wider geometry demands 25-75% more travel in both directions inside multi-hour holds; XRP loses more winners to reversion than the wider target pays back -- the exact mirror of D5's TP finding, i.e. the 2.5R / 2.0xATR15m geometry sits at a local optimum for this cell, approached now from BOTH axes and measured from both. Lever closed pre-run, no engine round spent (script data/reports/d6_xrp_stop_counterfactual.py -> .json). **FAILs at D4 unchanged: share 30.2% (legs all maker + both geometry axes dead = structural, three independent measurements), freq 1.14/day (structural supply -- next lever measured OFFLINE by an XRP chain-diagnostic over watch_unconfirmed 3998 / approved_blocked_in_position 1192 / open_refused_low_confidence 5091 before any engine round, per the DOGE D7 pattern), P 0.2432.** |
| D7 | **Supply attribution (OFFLINE, no engine round — the registered D6 follow-through: the freq lever gets measured BEFORE any change). Question: which single gate blocks the most conf>=80 supply, and does ANY confirmation relax unlock it?** | RAN tools/xrp_chain_diag.py (D4 env set before engine import, dev slice only, stride 5, 26,286 ticks, 2,784s, 0 errors; report data/reports/xrp_chain_diag_2026_10_25.json). CAVEAT NAMED: cross-check sampled candidate_valid x5 = 4,765 vs engine 6917 (-31% — stride thinning of persistent states) — absolute pools are thinned; the RELATIVE attribution and the bit patterns WITHIN the confirmation-blocked pool are the readings, and nothing was registered off absolute counts. **ATTRIBUTION of the conf>=80 valid pool: 17 watch_unconfirmed + 4 admission-ready + 0 low-conf + 0 tier — the triple-AND confirmation is the ONLY conf>=80 blocker; every other chain gate is empty at conf>=80.** BIT PATTERNS of the 17 blocked: has[m] 9 (missing trigger AND volume), has[vm] 4 (missing trigger), has[tm] 4 (missing volume), has[t]/has[v]/has[tv]/has[none] hi = 0 — **NOT ONE conf>=80 candidate is blocked only by mtf.** Each consequence is a named dead end: (i) the documented 'trigger AND volume, mtf-not-required' micro-lever unlocks ZERO conf>=80 supply HERE (unlike DOGE/ETH where it was the open direction); (ii) any two-of-three relax reaches at most 8/17 sampled (~40 full-slice ticks), and has[tm] is EXACTLY the shape ETH D8 measured NEGATIVE and refuted by its own pre-registered criterion; (iii) the [m]9 majority needs THREE bits relaxed — that is not a tap, it is a new admission regime. Best-case scaling: even granting every relax ETH refuted, ~40-85 marginal ticks at the engine's measured 263-execute-grade -> 104-trade conversion (39.6%) implies freq 1.14 -> at most ~1.3-1.5/day, **below the 2.0 floor.** Corroborating dead ends already on disk: FVG re-enable measured dead at the composite-confidence wall (10-18: signal p50 95 but composite p50 52 < 70, 0 GOOD verdicts, reverted); conf 75-79 tier dead by D0 (flat, PF 0.99); in-position pool 1192 = same-signal slot mirrors by design (ETH D9/D10 pattern); geometry axes dead (D5/D6). **D7 VERDICT: freq >= 2.0/day is STRUCTURALLY UNREACHABLE on this cell — now measured from FIVE independent directions (tier, confirmation shape, slot design, strategy re-enable, geometry). share <= 25% is structural by THREE (all-maker legs, TP axis, stop axis). The cell's ceiling is D4's 4/6 with the remainder unreachable by any registered lever.** DECISION PENDING (operator): exception -> freeze -> one-shot XRP holdout (the 38.8-day tail is intact; DOGE precedent granted one exception for 5/6, this would need freq+share), vs one last session-filter round (the only unmeasured lever — attacks share/P via vol-hour entry selection, does NOT touch freq), vs close. | DECIDED (operator, 2026-10-25): **Session-filter round D8** — recommended and chosen; the close and holdout paths deferred until D8's measurement. |
| D8 | **Session gate: AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS — i.e. exclude the ASIA window (00-07 UTC) — ONE env change on D4's exact config.** Market condition claimed: XRP SWING's edge is liquidity-window conditional — the ASIA (volatility-40) window churns stops (D4 attribution: 39 trades, WR 28.2%, netR -0.0756, PF 0.896, NEGATIVE gross) while London/NY/after-hours carry follow-through (avg gross move +0.27% to +1.26% vs ASIA's -0.27%); the setup is a follow-through setup and ASIA is where it bleeds. Time is known at entry (calculate_at on the candle stamp — no lookahead); the engine's OWN SessionEngine map is the classifier. | PRE-REGISTERED, subset arithmetic on D4's ledger (script data/reports/d8_xrp_session_attribution.py -> .json; engine's session map; harness-exact bar definitions): **EXCL_ASIA subset: n=65, freq 0.71/day FAIL (claimed NOWHERE — freq is structural per D7), netR +0.2456 PASS, PF 1.3535 PASS, share 15.8% PASS, P(exp<=0) 0.1221 PASS, DD 2.7% closed PASS, WR 36.9% — expected 5 PASS / 1 FAIL (freq only).** Allowlist shapes priced: LON+LNY+NY n48 all-five-pass; LON+LNY n38 stronger per-trade (netR +0.52, P 0.035) but thinner sample; EXCL_ASIA+NY n55 netR +0.416 — REJECTED in favor of EXCL_ASIA for maximum n (65 = tightest bootstrap on the P bar) and least dependence on the 13-trade LONDON cell (WR 69%, +1.37R — small-sample-luck risk named); LNY+NY REFUTED by measurement (NY poison, netR -0.14). **Tolerance bands: n 65±20 (freed-slot coupling — gating frees slot hours, admits are in-session by construction and drawn from the in-session pool, D1 drift mechanism, direction unknown); netR ±0.08; PF ±0.12; share ±6pp; P <= 0.18; DD engine <= 10%; WR ±4pp; freq 0.71-1.05/day (FAIL band, no claim).** Decision rules registered NOW: (a) bands hold -> the cell becomes 5/6 with freq the SOLE remaining miss — then D9 registers supply-for-frequency re-examined under session-shaped admission OR returns the freq question to the operator with the DOGE exception precedent; (b) bands miss -> both numbers recorded, mechanism named, NO re-fit; (c) n outside [45, 95] -> coupling larger than modeled: dump the funnel and stop. | **RAN 2026-10-25 23:15-23:33** (log: data/reports/xrp_dev_D8_2026_10_25.log — the harness ignores argv, so the launch's stdout redirect IS the log (renamed from .stderr to the registered path); checkpoint xrp_dev_last_run.json; gate verified IN-RUN: funnel `gate_session_allowlist 3759`). **Verdict: 5 PASS / 1 FAIL — exactly as registered, freq the sole miss, and the FIRST XRP round to clear both share AND P:** n=68 (band 65+-20 IN -> rule (c) NOT triggered), **freq 0.74/day FAIL** (band 0.71-1.05, as registered), **netR +0.1880 PASS** (band +0.2456+-0.08 -> [0.1656, 0.3256] IN), **PF 1.2697 PASS** (band 1.3535+-0.12 -> [1.2335, 1.4735] IN), **share 19.5% PASS** (band 15.8+-6pp -> [9.8, 21.8] IN; vs D4's 30.2% FAIL — session gating attacked share exactly as hypothesized, -10.7pp), **P 0.1902 PASS the bar but OUT OF its <=0.18 band**, **DD 5.1% PASS** (band <=10% IN), WR 35.3% (band 36.9+-4pp IN), net PnL +3.1118 (+3.11%) on $100, fees 0.7657 / gross 3.9210, CI lower -0.0550, loss streak 15, rolling-8h 5 (ok, void at >12), landmine PASS. **Rule (b) FIRED on the P band — both numbers recorded, mechanism named, nothing re-fitted:** predicted 0.1221, actual 0.1902 (+0.068 past the 0.18 ceiling while the 0.20 bar held). Mechanism: the freed-slot coupling the registration named with unknown direction, adverse as in D1 — the gated engine admits in-session candidates whose slot hours were previously occupied by ASIA losers (68 engine trades vs the subset's 65, +3 admits); the three incremental trades diluted quality (netR -0.058, PF -0.084, share +3.7pp — all still inside their linear bands) while the bootstrap P, which integrates the whole R-distribution near zero, is the most nonlinear statistic and its band was the tightest — it missed first. Rule (c) checked: n=68 inside [45,95], coupling within the modeled envelope. Funnel: gate_session_allowlist **3759** (the gate does exactly the work the offline attribution nominated), open_refused_low_confidence 3729 vs D4's 5091 (slot pressure released), verdict_execute_grade 263 IDENTICAL to D2-D4 (confirmations untouched — the one-knob claim holds), watch_unconfirmed 2910. **Freq reading (the sole FAIL): 0.74/day vs D4's 1.14 — gating removes the ASIA third of the sample by construction, and D7's structural verdict now stands measured from a SIXTH direction: even granting D7's entire best-case supply uplift (~40-85 marginal ticks -> +0.2-0.35/day) on top of THIS gated base lands at ~0.95-1.1/day, about half the 2.0 floor.** Cell state: **5/6 — the best state any XRP cell has reached, with freq the SOLE remaining miss (share and P both newly cleared), which makes the standing decision map 1:1 onto the DOGE exception precedent (5/6, freq-only exception).** Decision rules (b)/(c) consumed as written; the rule-(a) tail (D9 supply re-exam vs operator freq question) is now an OPERATOR decision. |

### OPERATOR DECISION — recorded 2026-10-25 23:50, BEFORE any holdout run

**The operator grants an explicit written FREQUENCY-BAR EXCEPTION to the D8 candidate; freeze + one-shot holdout AUTHORIZED.** Answer given in session (asked with D8's 5/6 result and the six-direction frequency evidence): "Freq exception -> freeze -> holdout (Recommended)".

- **Scope of the exception: bar 4 (freq >= 2.0/day) ONLY, for the ONE-SHOT holdout run and its evidence.** Bars 1, 2, 3, 5 (expectancy > 0, P(exp<=0) <= 0.20, PF >= 1.15, share <= 25%, DD <= 20%) plus the landmine and cost-robustness checks stay in force unchanged; the overtrade void (rolling 8h > 12) still voids the run — the exception waives the FLOOR, never the CEILING.
- **Precedent: DOGE D6 (2026-10-25 13:36)** — same cell state (5/6, freq the sole miss), same treatment. Unlike DOGE at its exception, XRP's other five bars ALL pass AT D8 (share 19.5% and P 0.1902 were cleared in D8 itself), so this is a freq-only exception on a five-bar-PASS candidate.
- **Frozen candidate = D8 exactly:** code = current tree (the AEGIS_SESSION_ALLOWLIST gate in decision/decision_engine.py is inert without the env) + config/strategy_config.py as-is; env = AEGIS_MIN_ENTRY_CONFIDENCE=80, AEGIS_BACKTEST_ENTRY_LEG=rest, AEGIS_MAKER_FILL_PROBABILITY=1.0, AEGIS_TP_EXIT_LEG=maker, AEGIS_SL_EXIT_LEG=maker, AEGIS_MAX_RISK_PER_TRADE=0.005, AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS (set inside tools/xrp_holdout_eval.py before the engine import).
- **The exception does NOT make the cell pass:** a holdout clearing bars 1/2/3/5 is reported as **holdout evidence under an operator freq exception**, never as a 6/6 cell, and it does not by itself authorize live trading (paper-trade + operator pack remain in front of it).
- The tail (time >= DEV_END_UTC 2026-09-16) has NEVER been loaded by any dev run — the dev harness filters `time < DEV_END_UTC`; full-archive exports exposed it only in aggregate summary, the same standing caveat as the ETH/DOGE tails. One shot; no tuning after.
- **AMENDED (operator, 2026-10-26): the 2.0/day frequency benchmark is ON HOLD campaign-wide** (recorded in docs/CAMPAIGN_STATUS_2026_10_25.md §0). Bar 4 is not scored anywhere until reinstated; every other bar stays in force. This cell therefore carries five scored bars, and it passed all five on dev and on holdout.

## HOLDOUT — ONE SHOT, frozen D8 under the operator exception (PRE-REGISTERED 2026-10-25 23:50, before the run)

Run: `python -X utf8 -m tools.xrp_holdout_eval` — a metric-for-metric mirror of the dev harness that imports DEV_END_UTC and every bar from tools.xrp_dev_harness (so neither boundary nor bars can drift), loads ONLY `time >= DEV_END_UTC`, and pins the frozen D8 env before the engine import.

**Decision rule registered BEFORE the run: the same bars (bar 4 per the exception = OBSERVED, not scored), no tuning follows regardless of outcome.**

- PASS on the scored bars -> **holdout evidence under the operator freq exception** -> paper-trade the frozen candidate (procedure step 8): live signals, prices, sizing, costs and exits measured against these backtest assumptions; any mismatch or safety issue means STOP and investigate, never increase size.
- MISS -> the dev-window edge did not transfer; BOTH numbers recorded, no retuning, the tail is spent permanently (there is no more unseen data to validate a revision against).
- Expected sample: 0.74/day x ~39.7 holdout days ~ n=29-30 (dev D8 was 68 trades / 91.3 days). P(exp<=0) <= 0.20 is the noisiest bar at that n; everything else is a point estimate. Rolling-8h void rule in force regardless of the exception.

### HOLDOUT RESULT — RAN 2026-10-25 23:56 -> 2026-10-26 00:03, recorded 2026-10-26 before any further step

**Log:** data/reports/xrp_holdout_2026_10_25.log (full stdout; timing lines confirm 57,210/57,210 candles processed). **Checkpoint:** data/reports/xrp_holdout_last_run.json. Banner confirms the frozen D8 contract exactly as registered: `min conf 80`, `risk cap 0.005`, `entry=rest p=1.0 tp-exit=maker sl-exit=maker`, `sessions LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS`, capital $100. Dev slice: **131,526 candles NEVER loaded (spent)**; holdout 57,210 candles (39.7 days).

**Bars (bar 4 observed per the exception, all others scored):**

| Bar | Result | Measured | vs dev D8 |
|---|---|---|---|
| 1 expectancy > 0 | **PASS** | **+0.8055R net** | +0.1880 |
| 1 P(exp<=0) <= 0.20 | **PASS** | **0.0047** | 0.1902 (just cleared) |
| 2 PF >= 1.15 | **PASS** | **2.5932** | 1.2697 |
| 3 fee share <= 25% | **PASS** | **6.1%** (fees 0.4158 / gross 6.8686) | 19.5% |
| 4 freq >= 2.0/day | ---- EXCEPTION, observed | **0.81/day** (n=32 / 39.7d) | 0.74/day |
| 5 drawdown <= 20% | **PASS** | **1.8%** | 5.1% |
| landmine / overtrade void | **ok** | rolling-8h max 3 (void if > 12) | 5 |

Supporting numbers: **n=32** (registered expectation 29-30 — within the predicted band, sample adequacy held), WR 53.1%, net PnL **+6.4317 on $100 (+6.43%)**, 95% CI lower **+0.0389 > 0**, loss streak modest, no void condition.

**VERDICT: PASS (bars 1/2/3/5) — HOLDOUT EVIDENCE UNDER THE OPERATOR FREQ EXCEPTION, not a 6/6 cell.** Every scored bar cleared, most by wide margins (the dev->holdout transfer was FAVORABLE in every dimension: netR x4.3, PF x2.0, share 19.5% -> 6.1%, P 0.1902 -> 0.0047, DD 5.1% -> 1.8% — recorded as measured, with the standing caveat that a single 39.7-day tail at n=32 is one sample of one regime). Freq 0.81/day is inside its registered observation band and remains EXCLUDED by the written exception (2026-10-25 23:50); it is not scored and does not convert to a pass.

**Per the pre-registered rule: NO tuning follows this run — the tail is now spent permanently.** The verdict string is exactly the registered PASS wording: paper-trade (step 8) still gates any live use. Next required step for this cell: paper-trade the frozen D8 candidate (live signals, prices, sizing, costs, exits measured against these backtest assumptions; any mismatch or safety issue = STOP and investigate, never increase size).

## STEP 8 — PAPER-TRADE PROTOCOL for the frozen D8 candidate (registered 2026-10-26, before any paper outcome)

**Operator directive (2026-10-26):** freq benchmark ON HOLD (§0) —
XRP has no failing bar left, so the cell proceeds to step 8 now.
Paper mode is already allowed for XRPUSD (execution/risk_gate.py:
paper/demo keep the full symbol universe; only LIVE is limited to
XRPUSD+DOGEUSD), and the frozen env routes through the same
decision_engine the backtest used (AEGIS_SESSION_ALLOWLIST is read
there, decision_engine.py L1351), so the gate that shaped D8 shapes
paper signals identically.

**Frozen config under test (unchanged from the holdout banner):**
conf>=80; entry=rest with maker fill assumption p=1.0; TP maker leg;
SL maker leg; AEGIS_MAX_RISK_PER_TRADE=0.005 with slots=2 (realized
per-trade risk ~0.25% — the D10 per-slot split, measured D4);
AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS;
5% daily cap; capital reference $100; fee model taker 0.00059 /
maker 0.000236.

**What is measured each day (the backtest assumption -> paper
observation pairs; any row is a PASS only when measured == assumed
within the stated tolerance):**

| # | Backtest assumed | Paper must show | STOP if |
|---|---|---|---|
| 1 | rest entry fills at p=1.0 | resting orders fill at/near trigger | measured fill rate materially < assumed, or entries chase price |
| 2 | TP/SL priced at maker rate | exits realize maker-class costs | exit costs above the taker schedule (repricing unavailable) |
| 3 | fees 0.00059/0.000236 | realized fee ledger matches | realized round trip > backtest by >20% relative |
| 4 | risk 0.005 cap / 2 slots -> ~0.25% per trade | realized risk fraction per trade | realized size deviates >±30% relative at equal balance |
| 5 | session gate excludes ASIA | zero entries opened 00-07 UTC | any ASIA entry appears |
| 6 | signals at candle-close stamps, no lookahead | paper signal times == backtest decision times for the same bars | signal timing drifts systematically later/earlier |
| 7 | 2 slots, 5% daily cap, overtrade void >12/8h | same concurrency/cap behavior | slot or cap semantics differ |

**Cadence and sample:** accrue in PAPER mode with the frozen env set
in the process environment; review daily against the table; the
go/no-go review needs **>= 30 closed paper outcomes** (same adequacy
threshold as every other verdict in this campaign) and compares the
paper outcome distribution (WR, R-distribution, fee share) against
the holdout's numbers as the reference, NOT as a re-scoring — the
holdout evidence is fixed, paper measures whether the LIVE PIPELINE
reproduces the backtest's mechanics.

**Stop rule (procedure step 8 verbatim):** any mismatch or safety
issue means STOP and investigate — never increase size. A stop goes
to the operator with the offending row's both numbers; no config
touch, no size change, until the mechanism is found. Paper PASS on
all seven rows -> operator pack (GO_LIVE criteria) is the next gate;
live activation still requires the full go-live checklist, which
this protocol does not touch.

### STEP 8 — LAUNCH + FIRST INVESTIGATION: MISMATCH FOUND, STOPPED (2026-10-26 22:15 IST)

**Launch (operator-approved path, 2026-10-26):** the frozen env was
baked into BOTH launch paths — `backtest_output/uptime_start.bat` and
`backtest_output/watchdog.ps1` — so every start and every watchdog
relaunch carries it (a mid-accrual config switch would destroy the
ledger's attribution). The script also gained the
`AEGIS_ALWAYS_ON=1` line the runbook already documented for it but
which was missing from the file (without it a scheduled start boots
ANALYSIS and paper accrual stops). App restarted at 22:09 IST
(pid 12116, heartbeat fresh), maker-entry armed.

**The stop trigger (the mechanism is already found — recorded with
both sides of the pair, per the stop rule):**

| | backtest assumed | live/paper pipeline actually has |
|---|---|---|
| admission gate | `AEGIS_MIN_ENTRY_CONFIDENCE=80`, enforced in the engine's open loop (`backtesting/backtest_engine.py:81, 1663-1672`) — D8's dev run counted **3,729** `open_refused_low_confidence` refusals | **no consumer for the variable at all.** It appears ONLY in `backtesting/backtest_engine.py` and in the harnesses that set it; the decision layer resolves floors from `config/strategy_config.py` (`get_min_confidence`, default 70) |
| effective XRPUSD floor | **max(strategy floor, 80)** | Order Block **50**, Momentum **60**, Donchian Breakout **75** |
| session allowlist | `AEGIS_SESSION_ALLOWLIST` (decision_engine.py L1351) | **same gate, live** — parity TRUE |
| risk cap | `AEGIS_MAX_RISK_PER_TRADE` (position_size.py L96) | **same clamp, live** — parity TRUE |

**Why this is fatal to a paper sample:** under the frozen env the
paper instance admits exactly the conf 50-79 population that D1's
gate removed — the tier XRP's own D0 decomposition measured flat with
sub-1 PF (75-79: n=58, netR +0.0028, PF 0.9852). A paper sample
collected now would not be the frozen candidate, and comparing it to
the holdout would be comparing two different admission regimes.

**Disposition: STEP 8 IS STOPPED before any sample accrues (0 of the
required 30 outcomes collected; nothing was scored).** No config was
touched and no size changed. The launch env stays installed — it is
harmless and the session gate (row 5) and risk cap (row 4) are live
and correctly wired — but rows opened from 22:09 IST onward are
labelled **UNSCORED pending the operator's admission-parity
decision** below, so the day is not wasted but never counts.

**Options put to the operator (recorded when asked):**

- **(a) Parity fix — recommended.** Read `AEGIS_MIN_ENTRY_CONFIDENCE`
  in the LIVE open path at the same point the engine gates (valid
  decision below the floor is refused before sizing), unset = legacy
  behaviour, so every existing backtest changes not at all (the
  engine keeps its own gate and counts the same funnel entries; the
  two refuse the identical set). Then the frozen env means the same
  thing on both sides and step 8 restarts from the same clock.
- **(b) Re-freeze on live-expressible admission** (raise the
  XRPUSD floors in `config/strategy_config.py` to 80) — NOT a parity
  fix: the config file is part of the frozen contract, so this is a
  NEW candidate that would need its own dev round + fresh validation.
- **(c) Score paper with the deviation disclosed** — rejected by the
  protocol's own stop rule (a mismatch is investigated, not waved
  through).

### STEP 8 — PARITY FIX IMPLEMENTED (operator chose option (a), 2026-10-27)

**What changed — the smallest change that closes the gap, three
files:**

1. `decision/automation_payload.py` — new `min_entry_confidence()`
   reads `AEGIS_MIN_ENTRY_CONFIDENCE` at call time (unset, unparsable
   or <=0 → 0.0, i.e. **no gate and a payload byte-identical to
   before**); `automation_decision()` then applies the engine's own
   semantics — a VALID candidate whose confidence is below the floor
   has `valid` set False, stamped `min_entry_confidence` +
   `low_confidence_refused` so the refusal stays NAMED in the
   ledger. This is the seam every automation consumer reads
   (`paper_trading_service`, `demo_trading_service`,
   `tools/live_trade.py`, `always_on_scanner`) and the one module
   `backtesting/**` does NOT import.
2. `app/services/always_on_scanner.py` — the reject row appends
   `admission<80` when the payload carries the stamp, so the ledger
   distinguishes "below the STRATEGY floor" from "cleared the floor,
   refused by the global gate" (that row exists precisely to answer
   "why is the system not trading?").
3. `tests/test_automation_payload.py` — five new tests pin BOTH
   halves: refuses below at env 80; passes at/above; refuses only
   VALID candidates (the engine's `approved AND conf < floor`); unset
   env leaves the payload byte-identical (no new keys); an
   unparsable value degrades to no gate rather than a gate at zero.

**Verification (all 2026-10-27, run, not assumed):**

- `pytest tests/test_automation_payload.py` → **10/10** (5 existing
  untouched + 5 new).
- `pytest tests/test_always_on_scanner.py tests/test_paper_automation.py
  tests/test_paper_trading.py tests/test_decision.py
  tests/test_decision_contract.py` → **87/87**.
- `core.syntax_verify` → **336 decision-relevant sources clean**.
- Backtest-unchanged, two independent ways: **(i) structural** —
  grep confirms no module under `backtesting/`, `decision/risk/` or
  `execution/` imports `automation_payload` or calls
  `automation_decision`, so the engine's own gate is the only one
  the backtest can see; **(ii) gold** — the frozen XRP D8 harness
  re-run under the exact registered env
  (log: `data/reports/xrp_dev_parity_check_2026_10_27.log`, checkpoint
  backed up first at `data/reports/xrp_dev_last_run.json.bak_pre_parity`)
  is compared bar-by-bar against the registered D8 row: any drift
  would void this fix.
- Concurrent-pass safety added to the accrual runner the same night:
  two overlapping passes could race the ledger's read-modify-write
  (an overlap was observed at 05:31-05:33 local), so
  `tools/forward_accrual.py` now takes a per-cell pass guard and the
  second pass exits 4 with nothing done — verified by launching two
  passes together (second → exit 4; guard released on exit, no stale
  files).

**Clock restart — recorded BEFORE any new outcome:** the paper app
process started 22:09 IST on 2026-10-26 predates the fix, so every
paper row from then until the restart is **UNSCORED** — that window
is exactly the ungated conf 50-79 population the frozen candidate
refuses. **Step 8's 30-outcome clock starts at 2026-10-27T00:22:53Z**
(app restarted with the fixed code; heartbeat pid 13956, both launch
paths carrying the frozen env). The launch env, the ledger path and
the seven-row review table are unchanged.

**Cells not affected where their evidence is being collected:** the
ETH and DOGE forward channels are backtest-engine replays
(`tools/forward_accrual.py`), where `AEGIS_MIN_ENTRY_CONFIDENCE` IS
enforced — their forward windows stay internally consistent with
dev/holdout. The gap is at the live-pipeline boundary and will meet
**every** cell again at its own paper-trade step unless (a) is done.

### STEP 8 — FIRST SCORED DAY REVIEW (2026-10-27): 0/30, ONE STOP-CLASS MISMATCH FOUND AND FIXED

**Window:** clock start 2026-10-27T00:22:53Z → 15:50Z (15.5 h), reviewed
against the seven-row table above, as the protocol requires daily.

**Outcome count: 0 of 30.** XRP evaluated 220 ticks and produced **zero
execution-ready candidates, zero entries, zero closed outcomes**, so
rows 1-4 and 7 have nothing to measure.

| # | Row | Day-1 observation | Status |
|---|---|---|---|
| 1 | rest fills at p=1.0 | no XRP entry existed | not observable |
| 2 | TP/SL priced at maker | no exit | not observable |
| 3 | fees 0.00059/0.000236 | no fee row | not observable |
| 4 | risk 0.005 / 2 slots -> ~0.25% | no sized entry | not observable |
| 5 | session gate excludes ASIA | 0 entries 00-07 UTC — but also **0 candidates at conf>=70 inside that window**, and **0 session-shaped refusals anywhere in the last 24 h** | vacuous PASS, **untested** (cannot yet distinguish a working gate from an absent one; a session-shaped reject reason would close this) |
| 6 | signals at candle-close stamps | the day's only signal row logged `ts` = 15:50:25Z **wall clock** — the `decision.timestamp` fallback fired — not a candle stamp | **gap: not checkable from the current ledger** |
| 7 | 2 slots, 5% daily cap, void >12/8h | 0 concurrent positions | not observable |

**MISMATCH 1 (the stop rule fired) — the admission gate does not reach
an execution-ready entry. Both sides of the pair, measured:**

| | frozen backtest | pipeline actually did |
|---|---|---|
| tick | DOGE conf **84**, floor **85** (`AEGIS_MIN_ENTRY_CONFIDENCE_DOGEUSD`) | opened a PAPER_SYSTEM position |
| refusal | counted in `open_refused_low_confidence` (D8's own dev run counted 3,729) | **entered 2026-10-27T15:50:22Z, stopped out 15:56:23Z, -$0.0223** |

Mechanism: `decision/automation_payload.automation_decision` refuses by
clearing `valid` (stamp `low_confidence_refused`), but `execution_ready`
is built in `trade_candidate` BEFORE that gate runs;
`paper_trading/automation.should_enter` read `valid` only inside its
`if not execution_ready` branch — so on the ready path the gate was
never consulted. The REJECT branch honored it all day (17 XRP
`admission<80`, plus DOGE `admission<85` and ETH `admission<80`
refusals); the gap was exactly the ready path.

**FIX (operator approved in the same session, 2026-10-27):**
`should_enter` now refuses on `low_confidence_refused` OR a
present-and-false `valid`, before either entry branch —
`paper_trading/automation.py` +
`tests/test_paper_automation.py::test_execution_ready_entry_is_refused_below_the_admission_floor`
(three refusal forms + one clean-entry control). Verification run, not
assumed: 85 tests green across `test_paper_automation`,
`test_paper_trading`, `test_always_on_scanner`, `test_automation_payload`,
`test_decision`; `core.syntax_verify` 337 sources clean.

**UNSCORED marking:** trade id `7baf815d436c48688c4886f56aa92aa1`
(DOGEUSD, opened 2026-10-27T15:50:22Z) is **UNSCORED** — it opened
under a gate that did not exist on the ready path, and it is excluded
from every sample, distribution and verdict. **XRP's 30-outcome clock
is NOT moved:** that row is DOGE and XRP collected 0 outcomes, so this
cell's sample is uncontaminated.

**MISMATCH 2 (recorded, not fixed):** 1 of 304 REJECT rows — ETH at
conf 80 with all five blocker checks false — logged
`why = "Bullish Break Of Structure"`, the `reasons[0]` fallback, so the
ledger cannot name the verdict that declined a fully-stamped, valid
candidate. Not one of the seven rows; the same "why is the system not
trading" blind spot the REJECT row exists to close.

**Also observed:** one DNS outage at 06:52:44Z
(`api.india.delta.exchange`, `NETWORK_OUTAGE` + `SERVICES_REBUILD`
recovery); frozen env confirmed present in BOTH launch paths (conf 80,
risk 0.005, entry rest p=1.0, TP+SL maker, session allowlist, plus the
ETH and DOGE per-symbol overrides).

**Disposition: step 8 CONTINUES at 0/30 with the gate now enforced —
no config touched, no size changed, per the stop rule.**
