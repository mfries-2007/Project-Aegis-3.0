# XRP SWING — win-rate campaign, registered 2026-10-31

Operator order: XRP SWING only. Change filters and strategy until the cell
clears **≥75% win rate, positive PnL, low fee share (<25%), higher frequency**.
Test on 10 days first; on success scale to 50 → 100 days → 1 year (backfill as
needed). Whatever fails gets changed and re-tested; the loop continues until
there is a real-money runnable XRP SWING cell.

## 1. Why the win rate was stuck at ~35%

Win rate is not a filter property, it is a **target/stop ratio** property:

    break-even WR = 1 / (1 + TP_R)

With the mode default `SWING_TP_R = 2.5`, break-even is 28.6%, and the measured
XRP cells sat at ~35% — profitable on paper but never remotely 75%. Two
hardcoded constants pinned it there:

| constant | effect |
|---|---|
| `decision/risk/swing_geometry.py: SWING_TP_R = 2.5` | target 2.5× risk |
| `decision/decision_engine.py: tp_floor = 0.0045` | any target closer than 0.45% of price refused, i.e. every sub-1R target on a 0.47% stop |

## 2. Changes made (all default-off / byte-identical when unset)

1. **`decision/risk/swing_geometry.py`** — per-symbol geometry overrides,
   read per call so one process can run a registered round:
   - `AEGIS_SWING_TP_R` / `AEGIS_SWING_TP_R_<SYMBOL>`
   - `AEGIS_SWING_STOP_ATR_MULT` / `AEGIS_SWING_STOP_ATR_MULT_<SYMBOL>`
   Unset → `SWING_TP_R` (2.5) and `SWING_STOP_ATR_MULT` (2.0), plus the
   existing `SWING_TP_R_BY_SYMBOL` for ETH (3.5). No other cell moves.

2. **`decision/risk/fee_wall.py`** — new `min_target_fraction()`: the target
   must pay its own round trip inside `FEE_TO_RISK_MAX`, the same rule the
   stop floor already applies to risk. Taker/taker 0.472%, maker-entry p=1
   0.3304%. This is derived, not copied, so a fee-tier change moves both.

3. **`decision/decision_engine.py`** — the hardcoded `0.0045` target floor is
   replaced by `_target_distance_floor()`, which uses the live fee schedule
   with the exit priced as **taker** (a stop or managed exit crosses the
   spread — assuming a maker exit is the one assumption that would
   under-price a real trade). `AEGIS_TP_FLOOR` / `AEGIS_TP_FLOOR_<SYMBOL>`
   overrides it for a registered round.

4. **`config/strategy_config.py`** — `AEGIS_RESEARCH_STRATEGIES` lets a round
   declare the exact strategy set under test, replacing the static enabled
   list and skipping mode/pause gates for that process only. Never set in
   `.env`; the app cannot run under it.

5. **`decision/decision_engine.py`** — `AEGIS_SWING_MODE_GEOMETRY=1` forces
   SWING to use the mode geometry instead of trusting a strategy's own
   structural levels. Without it a geometry round measures NOTHING: g02's
   two trades landed at exactly 3.0R (entry 1.3809 / SL 1.3742 / TP 1.4009)
   while the round asked for 0.7R, because the strategies' own targets won.

6. **`decision/trade_filter.py`** — the RR admission floor was hardcoded at
   2.0 for SWING, which makes every sub-1R design illegal before it can be
   a candidate. `AEGIS_MIN_RR` overrides it for a round; unset keeps 1.5
   SCALP / 2.0 SWING.

7. **`tools/xrp_swing_lab.py`** — the measurement harness: one config per
   process, fixed window, reports trades/day, WR, PF, net PnL, fee share,
   drawdown, avg win/loss in R, exit mix, per-strategy WR and the decision
   funnel, and writes `data/reports/xrp_lab_<tag>.json`.

## 3. Round log (10 days: 2026-10-18 → 2026-10-28, 14 400 1m candles)

| round | geometry | filters | trades | WR | net | fee share | verdict |
|---|---|---|---|---|---|---|---|
| g01 baseline | TP 2.5R, 2.0×ATR, 1 slot | conf 80, D8 session gate, OB/Momentum/Donchian | 0 | – | 0 | – | FAIL — 1422/1610 fires outside the session gate, 0 valid candidates |
| g02 | TP 0.7R (ignored), 3.0×ATR, 2 slots | conf 0, no session gate | 2 | 0% | −0.5575 | 13.6% | INVALID as a geometry round — both trades used the strategies' own 3.0R targets |
| h01-h17 | TP 0.5–0.67R, mode geometry forced, stop 3.0–3.5×ATR15m | conf 0, RR floor cleared, no session gate, 2–3 slots | 4–10 | see table below | | | |

The derived target floor works: `gate_tp_distance_floor` fell from 116
(2-day probe) to 18 and 108 candidates reached `candidate_valid`. But g02 is
NOT a valid geometry measurement — inspecting the fills showed entry 1.3809,
SL 1.3742, TP 1.4009 and entry 1.3129, SL 1.3023, TP 1.3447, i.e. exactly
3.0R both times. The strategies' structural targets overrode `--tp-r`.

So the real blockers, in order, were:

1. hardcoded 0.45% target floor (fixed: derived);
2. SWING trusting strategy levels, which makes any target knob inert
   (fixed: `AEGIS_SWING_MODE_GEOMETRY`);
3. `trade_filter`'s hardcoded RR ≥ 2.0 for SWING, which makes a sub-1R
   design inadmissible by construction (fixed: `AEGIS_MIN_RR`).

With all three fixed, `--tp-r` actually governs the trade. That is what
h01–h08 measure. Entry supply is still the open limit: 1610 strategy fires
in 10 days, 11905 bars never produce a valid candidate, and the SWING triple
confirmation plus the GOOD tier leaves a handful of execute-grade events.

### 3.1 The h-series (10 d, 2026-10-18 → 2026-10-28)

All rounds below share `--mode-geometry --min-conf 0 --sessions none`.
`fee share` is fees/gross, so a negative value means gross PnL was
negative and the ratio is meaningless.

| round | geometry | legs | n | WR | PF | net | fee share | /day |
|---|---|---|---|---|---|---|---|---|
| h01_tp50_s30 | TP 0.5R, 3.0× | taker | 5 | 80.0% | 1.58 | +0.152 | 30% | 0.50 |
| h02_tp60_s30 | TP 0.6R, 3.0× | taker | 4 | 100% | ∞ | +0.504 | 9% | 0.40 |
| h02_d8session | TP 0.6R, 3.0× | taker | 8 | 75.0% | 1.49 | +0.250 | 31% | 0.80 |
| h02_makerlegs | TP 0.6R, 3.0× | rest/maker | 8 | 75.0% | 1.59 | +0.298 | 18% | 0.80 |
| h02_maker_d8session | TP 0.6R, 3.0× | rest/maker | 4 | 100% | ∞ | +0.525 | 5% | 0.40 |
| h02_maker_slots3 | TP 0.6R, 3.0× | rest/maker | 10 | 70.0% | 1.23 | +0.112 | 33% | 1.00 |
| h02_core4 | TP 0.6R, 3.0× | taker | 5 | 20.0% | 0.12 | −0.888 | – | 0.50 |
| h02_plus_donchian | TP 0.6R, 3.0× | taker | 10 | 50.0% | 0.51 | −0.611 | – | 1.00 |
| h02_loose_confirm | TP 0.6R, 3.0× | taker | 7 | 57.1% | 0.65 | −0.280 | – | 0.70 |
| h04_tp60_s35 | TP 0.6R, 3.5× | taker | 4 | 100% | ∞ | +0.506 | 8% | 0.40 |
| h05_adx_tp60 | TP 0.6R, 3.0×, ADX only | taker | 4 | 25.0% | 0.17 | −0.626 | – | 0.40 |
| h06_all_tp60 | TP 0.6R, 3.0×, full roster | taker | 10 | 50.0% | 0.51 | −0.611 | – | 1.00 |
| h07_retry | TP 0.6R, 3.0× | taker | 5 | 80.0% | 1.99 | +0.162 | 20% | 0.50 |
| h08_tp55_s30 | TP 0.55R, 3.0× | taker | 5 | 80.0% | 1.75 | +0.197 | 25% | 0.50 |
| h09_tp65 | TP 0.65R, 3.0× | taker | 4 | 100% | ∞ | +0.551 | 8% | 0.40 |
| h11_tp59_maker_slots3 | TP 0.59R, 3.0× | rest/maker | 5 | 80.0% | 2.09 | +0.174 | 12% | 0.50 |
| h12_tp60_s35_slots3 | TP 0.6R, 3.5× | rest/maker | 5 | 80.0% | 1.97 | +0.162 | 11% | 0.50 |
| h13_tp57_maker_slots3 | TP 0.57R, 3.0× | rest/maker | 7 | 71.4% | 1.28 | +0.088 | 27% | 0.70 |
| h14_tp61_maker_slots3 | TP 0.61R, 3.0× | rest/maker | 8 | 62.5% | 0.89 | −0.052 | – | 0.80 |
| h17_tp59_slots2_maker | TP 0.59R, 3.0× | rest/maker | 4 | 100% | ∞ | +0.516 | 5% | 0.40 |

**What the h-series established (10 d):**

1. The geometry knob is real. With the target actually governing the
   trade, the same entry population moves from ~35% WR at 2.5R to
   75–100% WR at 0.55–0.65R. That is arithmetic, not alpha — the
   break-even WR at 0.6R is 62.5%.
2. **Strategy breadth is not the lever.** The full roster (h06) and
   ADX-alone (h05) both lose; the ±1R-at-0.6R drawdowns dominate a
   10-trade sample. Widening the roster raises n but adds the losing
   strategies, which is why `--strategies` stays at the config default
   for the ladder instead of "all".
3. **Taker legs fail the fee bar.** The same population scores 31%
   fee share as taker and 18% as maker (h02_d8session vs h02_makerlegs).
   At 0.6R the risk distance is small, so leg choice is worth more than
   any filter tried here.
4. **Maker legs are not free.** Forcing rest entries cuts n roughly in
   half at the same window (8 → 4 for h02_maker_d8session) because
   unfilled limits simply vanish. Those unfilled limits are also the
   adverse-selection cases a real book would have to survive, so the
   maker cells are optimistic and the taker cell is the conservative
   bound. The 50-day rung runs **both**.
5. No 10-day cell is evidence. n = 4–10 with 0.55–0.65R targets is a
   coin-flip sample; every one of these numbers is ±15 points of WR.
   The ladder exists precisely to kill the ones that were luck.

### 3.2 Harness trap found on the 50-day rung (2026-11-01)

The first 50-day launch (`tools/xrp_swing_ladder50.sh`, v1) dropped
`--min-rr 0.5`. The run reported **72000 candles, 62 execute-grade
verdicts, 0 valid candidates, 0 trades** and looked like a collapsed
edge. It was not:

`decision/trade_filter.py` defaults the SWING RR floor to **2.0R**. A
0.6R design is then
rejected outright — every candidate carries the single reason
`Trade filter rejected candidate`, and the funnel shows
`verdict_execute_grade 62 / candidate_valid 0`.

A 10-day reproduction with the same omission returned 0 trades on the
exact window that had produced 8, which is how the omission was caught
(the probe `tools/_probe_50d_reasons.py` tallied the reasons on
execute-grade candidates only — the aggregate rejection counter is
dominated by no-signal bars and hides this).

**Rule for every future round on a sub-1R geometry: `--min-rr` is
mandatory.** A 0-trade result on a sub-1R config is a missing floor
until proven otherwise, never a market verdict.

### 3.3 The t-round: frequency lever found (12 d, 2026-10-17 → 2026-10-28)

**The binding constraint on the h-cell was ADMISSION TIER FLOORS, not signal
supply.** The 12-day probe measured 468 valid candidates and only 9
execute-grade events: `verdict_engine`'s SWING tiers sit at confidence
75 / 82 / 90 (GOOD / CONVICTION / INSTITUTIONAL), and 2.5R-era confidences
rarely clear 82. Lowering the three floors is the frequency knob.

`AEGIS_SWING_GOOD_CONF` / `AEGIS_SWING_CONV_CONF` / `AEGIS_SWING_INST_CONF`
(and the matching `--good-conf/--conv-conf/--inst-conf` lab flags) are
default-off: unset → 75/82/90, byte-identical to the frozen D8 cell. Set
in a supplied environment they only move one round.

| round | tier floors | geometry | slots | n | /day | WR | PF | net | fee share | verdict |
|---|---|---|---|---|---|---|---|---|---|
| t75 | 75/82/90 (frozen) | TP 0.60R, 3.0× | 2 | 7 | 0.58 | 100% | ∞ | +0.895 | 9.4% | FAIL — frequency only |
| t68 | 68/76/86 | TP 0.60R, 3.0× | 2 | 11 | 0.92 | 81.8% | 2.36 | +0.39 | 15% | FAIL — frequency only |
| **t55** | **55/62/75** | **TP 0.60R, 3.0×** | **4** | **15** | **1.25** | **86.7%** | **2.97** | **+0.520** | **16.6%** | **PASS** |

The t55 cell clears every bar at once (`data/reports/probe_t55.log`):
win rate 86.7% ≥ 75, net PnL +0.5198, PF 2.97 ≥ 1.15, fee share 16.6% ≤ 25,
1.25 trades/day ≥ 1. The three h-cell failures were all geometry-plus-
admission, and this is the first cell where lowering the floors bought
frequency **without** spending win rate — because the 0.6R target is worth
more than the confidence points being given up.

Honest reading of the sample: n = 15 at 0.6R with a 3.0×ATR stop. The
break-even WR at 0.6R is 62.5%, so 86.7% carries ~24 points of margin, but
±15 points is still inside one standard error of 15 trades. This is a
**pass to the next rung**, not evidence of an edge.

Still short of the operator's 2/day target: 1.25/day is the ceiling of this
leverage set. Slots 3→4 and the floors were the two levers; the third
(supply) is structural and was measured to be 468 valid candidates, so the
next frequency step has to come from admitting a *lower*-confidence
population and paying for it in WR — exactly what the 50-day rung tests.

### 3.4 Harness trap on the 50-day rung (second one, same launcher)

The v1 launcher wrapped every cell in `timeout 5400 python ...`. Under the
scheduled shell that resolved to **exit=127 (command not found)** for all
three cells, and because the wrapper's stderr was swallowed by the log
redirect the ladder printed `LADDER50 DONE` with zero measurements. A
wall-clock cap on a legitimate 20–40 minute run buys nothing; v2
(`tools/xrp_swing_ladder50.sh`) runs the raw interpreter and records `rc=`
per cell.

**Rule: a ladder that reports DONE must also report the rc of every cell,
and a cell with no `trades` line is a harness failure, never a result.**

### 3.5 The 50-day rung FAILED the 12-day PASS (decisive)

Same cell as t55 (`data/reports/xrp_lab_L50_taker.log`), 2026-09-08 →
2026-10-28, 72 000 1m candles:

| | 12 d (t55) | 50 d (L50_taker) |
|---|---|---|
| trades | 15 | 126 |
| trades/day | 1.25 | **2.52** |
| win rate | 86.7% | **63.5%** |
| PF | 2.97 | **0.934** |
| net | +0.520 | **−0.3416** |
| fee share | 16.6% | **195.2%** |
| max DD | – | 2.15% |
| max loss streak | – | 7 |
| exits | – | TP 80 / SL 46 |

**Frequency was solved and the edge was not.** 2.52 trades/day beats the
operator's 2/day target, so slots 4 + tier floors 55/62/75 is the correct
frequency lever. But 63.5% WR against a 62.5% break-even at TP 0.6R means
**~1 point of edge**, and 126 trades × (+0.016R average) is +2R gross —
which 0.65% of fees erases completely.

The 86.7% on 12 days was noise, exactly as §3.1.5 warned. **The ladder did
its job: it killed a lucky cell before it went live.**

Consequence for the campaign: no geometry sweep can reach 75% WR + profit
here. WR is a function of TP_R (break-even = 1/(1+TP_R)), so moving TP only
walks the population along the break-even line. A 75% WR that is *also*
profitable needs TP_R > 0.333 **and** a real entry edge, and the measured
edge is ~1 point. The lever has to be the entry population, not the exits.

### 3.6 Why the roster could not produce it (and what was ported)

The XRP roster is **100% trend/breakout**: Order Block, Breakout, Momentum,
Donchian, ADX Pullback, FVG, CHOCH. Trend entries produce 30–45% WR at 2R+
by construction. The two engines that are *designed* to hold a 70–80% win
rate — Connors RSI(2) reversion and Bollinger+RSI reversion — existed in
`strategy/` for **BTC and ETH only**. XRP had VWAP Reversion and nothing
else in that family, so the high-win-rate population was simply absent from
the cell under test.

Ported (2026-11-01):

- `strategy/xrp/rsi_reversion.py` → `XRPRSIReversion` (RSI2 13/87, stretch
  1.0 ATR, stop 1.5×5m-ATR, TP 1.0R — fee-wall safe).
- `strategy/xrp/bb_rsi_reversion.py` → `XRPBBRSIReversion` (RSI filter
  38/62, breach 0.20 ATR, pad 0.6 ATR).
- Registered in `strategy/registry.py::SYMBOL_STRATEGY_CLASSES["XRPUSD"]`,
  **deliberately NOT in `strategy/xrp/roster.py`** — a round can name them
  via the research allowlist, but the live XRP cell cannot switch to them
  until a ladder passes.

### 3.7 Three structural gates make a lone reversion signal inadmissible

Wiring the reversion pair in exposed gates that are correct for a trend
roster and impossible for mean reversion. Measured on the 3-day window
(`data/reports/rv02.log` … `rv07.log`):

| gate | what it did | status |
|---|---|---|
| research allowlist naming | engine fires on **base** names (`RSI Reversion`); per-symbol names (`XRP RSI Reversion`) fire nothing: 0 vs 257 `strategy_fired` | pass **both** forms |
| `len(confluence.reasons) < 2` | a reversion signal is a lone dissenter by construction | **knob added**: `AEGIS_MIN_CONFLUENCE_REASONS` / `--min-confluence`, default 2 |
| regime-conflict ban | a BUY into TRENDING_BEAR *is* the reversion edge | existing knob `AEGIS_REGIME_CONFLICT_GATE=0`, now exposed as `--waive-regime-conflict` |
| `trade_filter` RR floor | reversion TP is exactly 1.0R, so a floor of 1.0 rejects it on rounding | `--min-rr 0.9` |

**Remaining blocker (open):** with all four cleared the funnel is
byte-identical — 257 `strategy_fired`, 197 `leverage_clamped_to_ceiling`,
60 `gate_confluence_conflict`, **0 `candidate_valid`**. The survivors reach
`TradeCandidateEngine` with `strategy.valid == False` and `rr == 0`
(reasons `No valid strategy`, `Risk Reward below …`), i.e. the fired
reversion signal does not carry through the **strategy → candidate seam**.
Until that seam passes a fired reversion signal, no reversion round can
measure anything, and its 0-trade result is a harness verdict, not a
market verdict — the same trap class as §3.2 and §3.4.

## 4. The open question the next rounds answer

Frequency must come from *entry supply*, and win rate from *target/stop
ratio*. The rounds g03–g10 sweep both axes:

- TP_R ∈ {0.5, 0.6, 0.7, 0.85}, stop ∈ {2.5, 3.0}×ATR15m
- strategy sets: ADX Pullback alone; ADX+Momentum+Donchian+Order Block;
  the full XRP roster
- slots 2–3, confidence floor 0 / 60

The 75% bar is only meaningful together with a sample: a 2-trade cell is not
evidence. Rounds are graded on `trades ≥ 20` before the WR is even quoted.

## 5. Ladder after a 10-day pass

10 d → 50 d → 100 d → 365 d, same config, same tool, no re-tuning between
rungs (that is what makes the longer window a test instead of a fit). The 1m
XRP series already covers 400 days on disk, so no backfill is required unless
a rung needs earlier history.

## 6. Honest limits

- SWING requires the strict triple confirmation by prior evidence (D8 on ETH:
  two-of-three admitted a −0.017R population; D7 on DOGE: trigger-drop made
  n 3.3× but ran −0.13R marginal). Loosening it again is only justified by a
  registered round that beats those numbers on this geometry.
- A 75% win rate with a positive expectancy requires TP_R > 0.333 (else the
  target cannot pay even at 75%) and a real entry edge: at TP_R 0.5 the
  break-even WR is 66.7%, so 75% needs ~8 points of genuine edge. The
  geometry change makes it *possible*; it does not make it *true*.
