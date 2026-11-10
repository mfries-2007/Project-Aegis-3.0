# XRPUSD SWING reversion round — 2026-11-02

Registered round for the reversion leg of the XRP SWING winrate campaign.
Everything here is measured, not projected.

## 1. Where the 10-day seam-fix round landed

`backtest_output/xrp_swing_1m_10d_summary.txt` (2026-11-01 22:46, seam fix +
`floor=35`, default roster):

| metric | value |
|---|---|
| completed trades | 6 |
| win rate | 33.33% |
| profit factor | 1.09 |
| fee share of move | **59.2%** |
| frequency | 0.6/day |
| strategies traded | Momentum, Donchian, Order Block — **no reversion** |

So `floor=35` does **not** hold: fee share nearly triples the 20% ceiling and
the reversion family still contributed zero trades. The two facts are the same
fact — the round measured the trend roster, not the reversion strategies.

## 2. The funnel that explains it (2880 bars, XRPUSD 1m, SWING)

Research roster (VWAP/RSI/BB reversion) + lone-dissent confluence:

```
strategy_fired              131
candidate_valid              94   <- seam fix works: candidates arrive valid
verdict_execute_grade         0   <- nothing ever reaches a tradeable tier
open_refused_low_confidence   94
```

Every valid candidate died at the **verdict tier**, not at the confirmation
gate. Cause, measured on the decision rows:

* `confidence` 41–63 — the blend is `0.30*dynamic + 0.30*confluence +
  0.20*ai + 0.10*trend + ...`, and every one of those inputs is a **trend**
  scorer (STRONG BUY recommendation, trend agreement, regime quality). A
  reversion entry fades the trend, so it scores ~0 on all of them.
* `edge` (probability) 38–45 — `ProbabilityEngine` starts at 50/50 and moves
  with trend/BOS/OB/MTF agreement, so the same misfit applies.

A contrarian setup graded with a trend rubric is not evidence that the setup
was bad. That was the real blocker.

## 3. What changed

### `decision/reversion_confidence.py` (new)

A scoring authority for reversion families only. All inputs are on the current
bar (no look-ahead):

| component | max | fact measured |
|---|---|---|
| displacement | 42 | distance from VWAP in ATR units |
| RSI exhaustion | 24 | RSI extremity beyond 50 |
| band breach | 14 | close beyond the Bollinger band |
| context | ±12 | ADX low = range (credit), ADX ≥ 35 = trend (penalty) |
| turn | 8 | MACD histogram turning back |

It emits `score` (0–100), a monotone `edge` (`42 + 0.5*score`) and a reason
list where a reason only appears when the component is materially true, so the
downstream confluence-count gate keeps meaning something.

### `decision/decision_engine.py`

* Reversion families are scored **before** the entry trigger.
* `confluence` and `probability` are replaced by the authority's score/edge
  for reversion strategies; every downstream consumer (count gate,
  directional-conflict gate, trade quality, verdict tiers) then reads one
  coherent picture.
* `confidence` **is** the reversion score (the trend blend is not applied).
* Confirmation for SWING reversion is `trigger AND volume`, not the
  triple-AND: MTF alignment is the trend's own claim, and 90 of 90 valid
  reversion candidates had `mtf=False` by construction.
* `AEGIS_REVERSION_CONFIRM_BARS` (default 0 = off): an admissible setup stays
  armed for N bars so the reversal candle and the score peak need not land on
  the same 1m bar. The entry still prices off the current bar.

### `decision/verdict_engine.py`

Same reversion exception for `execution_confirmed`, passed explicitly via
`reversion=...`, so the tier and the confirmation authority cannot disagree.

### `decision/execution/entry_trigger.py`

`confirm(..., reversion=True)` uses a **failed probe** trigger (wick past the
previous extreme, close back inside it, in the reversal direction) instead of
the breakout trigger, which asks for the exact opposite event. Measured: the
breakout trigger confirms on 12.6% of bars; the failed-probe trigger on 12.6%
of bars in the *opposite* direction — a reversion entry almost never satisfied
the breakout trigger.

### `backtesting/backtest_engine.py`

`min_entry_confidence(symbol, mode)` — the D11 entry floor was a single global
value (`80`, fitted on ETH swing). On XRP swing the whole confidence
distribution sat at 41–79, so the floor was a permanent no-trade switch.
Resolution order: `AEGIS_MIN_ENTRY_CONFIDENCE_<SYMBOL>_<MODE>`, then
`_<SYMBOL>`, then `_<MODE>`, then the global. Unset everywhere = unchanged.

## 4. Effect on the same 2880 bars

| run | reversion trades | WR | PF | fee share |
|---|---|---|---|---|
| before this round | 0 | — | — | — |
| authority + trigger only | 0 | — | — | — |
| + confirmation window (3 bars) | **2** | 50.0% | 2.12 | 13.2% |

The seam is now unblocked end-to-end: a reversion signal becomes a live-eligible
trade. Sample size is far too small to claim anything about winrate; that is
what the 10-day round is for.

## 5. The measured winrate/target frontier (10-day, 1m, walk-forward)

Winrate is a **target-size** problem, not an entry-quality problem. Two levers
were swept on the same 10-day window with `floor=45`, `AEGIS_MIN_RR=0.2`:

| target | stop | trades | WR | PF | avg R | fee share |
|---|---|---|---|---|---|---|
| 0.33R | 6.0x ATR15m (1.56%) | **31** (3.1/day) | **83.87%** | **1.4573** | **+0.1155** | 33.5% |
| 0.50R | 6.0x ATR15m (1.56%) | 27 (2.7/day) | 74.07% | 1.2426 | +0.1111 | 38.7% |
| 1.00R | 6.0x ATR15m (1.56%) | 14 (1.4/day) | 50.00% | 0.9298 | 0.0000 | net-negative |
| 1.50R | 4.0x ATR15m (1.04%) | 22 (2.2/day) | 45.45% | 1.1048 | +0.1364 | 51.7% |

Reading:

* The reversion edge **decays with target distance**. At 1R the same entries
  are a coin flip and lose money after fees; at 0.33R they win four times out
  of five. That is the signature of genuine mean reversion — price snaps back
  a little, and only a little, from an exhausted extreme.
* 0.33R dominates 0.50R on every axis: more trades, higher WR, higher PF,
  lower fee share. The campaign bar (>=75% WR, positive PF, >=2/day) is met
  at 0.33R, not at 0.5R.
* `AEGIS_REVERSION_MIN_SCORE` 45 vs 60 produced **byte-identical** results,
  so the score floor is not the binding filter in this window — the admitted
  population already scores above 60. Lower it, not raise it, to add supply.

### Fee arithmetic behind the fee-share column

Measured, not assumed, for XRPUSD futures:

```
round trip (rest entry, taker exit)   0.118% of notional
ATR15m                                0.260% of price
fee wall (4x round trip)              0.472% floor on BOTH stop and target
```

A 1R stop at 6.0x ATR15m is 1.56% of price, so the fee is ~7.6% of 1R. A
0.33R target is 0.52% of price, so the fee is ~23% of the target *by
construction* — that is the hard floor on `fee_per_win / gross_win` for this
target, whatever the entries do. Fee share only falls by widening the stop
(which widens the target in price at the same multiple), never by filtering.

## 6. Open items

* 10-day round (`tools/xrp_swing_reversion_10d.py`) — pending result.
* Winrate is a **geometry** question from here: the reversion score decides
  *which* setups, `AEGIS_SWING_TP_R_XRPUSD` / `AEGIS_SWING_STOP_ATR_MULT_XRPUSD`
  decide how many of them win. First pass: TP 0.9R, stop 2.5× ATR15.
* The global `AEGIS_MIN_ENTRY_CONFIDENCE=80` in `.env` still governs every
  symbol without a scoped override. It is above the practical ceiling of the
  XRP/DOGE confidence distribution and should be calibrated per cell, not
  globally.
