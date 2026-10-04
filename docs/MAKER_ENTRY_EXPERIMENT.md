# Maker-entry experiment — pre-registered design

**Created 2026-09-24.** Status: DESIGN (the lever itself shipped 2026-09-23,
commit 760914f; the demo rollout and the verdict are open).

The question this experiment answers, in one sentence: **do resting post-only
limit entries at our levels actually keep the ~30% fee discount, or does
adverse selection eat it?**

The fee arithmetic is not in doubt. Delta taker is 0.05% (+18% GST); maker is
0.02% (+GST) — a round trip of 0.118% taker vs ~0.047% maker, a ~60% cut, and
the rounds measure fee drag every time (see the launcher's COST HEADLINE).
What is in doubt is the *fill*: an order that rests at a level fills
preferentially when price is passing through, and at our distances that is
exactly the state in which a continuation was more likely than a reversal.
A 0.07%/side saving that costs 1 tick of entry quality is not a saving.

## What already exists (do not rebuild)

| Piece | Where | What it gives us |
| --- | --- | --- |
| Rest-vs-take verdict per candidate | `decision/risk/maker_entry.py` | MAKER_REST when the level is a genuine pullback target (BUY below price / SELL above, within 1.5 ATR), else TAKER (take-if-crossed). Dampen-only: never blocks. |
| Resting-order trial bed | `paper_trading/engine.py` (`rest_candidate`, `update_resting`) | Parks a post-only limit, fills **at the limit price** with the maker fee when price retraces in, cancels after `MAKER_REST_TIMEOUT_BARS` (12) unfilled, never chased. |
| Maker/taker fee split proven | `tests/test_maker_entry.py` | Identical trade through both paths: maker net PnL strictly beats taker. |
| `entry_order_type` on the position | paper engine + `Schema.md` | Survives restart, so post-hoc analysis can split maker vs taker fills. |
| Exchange support | `order_manager.place_limit_order(post_only=True)` | Demo rollout needs the rest/replace loop only. |

## Measurement definitions (the experiment's dependent variables)

Recorded per maker attempt, then aggregated per strategy × mode:

1. **Fill rate** = rests filled / rests placed. Timeout cancels count as
   misses. Gate: ≥ 50%.
2. **Adverse selection (the money question)** = mean signed move *against* the
   position over the 5 candles after the fill, in ATR units, measured from the
   fill price. Compare against the same statistic for taker entries of the
   same strategy: maker fills must not be systematically worse by more than
   the fee saved.
3. **Fee saving realized** = Σ(taker fee that would have been paid − maker fee
   actually paid) across filled rests, in account currency, per round.
4. **Missed-opportunity cost** = PnL of the trades whose rest timed out (the
   signal fired, the limit never filled) ÷ count. This is the price of the
   discount; it is why fill rate and adverse selection must be read together.

## Sequential design (three stages, each with a stop rule)

**Stage 0 — paper (now).** All rests happen in the paper engine. Read `fill
rate` and `adverse selection` per strategy. Stop rule: a strategy whose
paper fill rate is < 25% is dropped from the trial (its levels are too far
from price to rest — the geometry check's 1.5 ATR cap is not tight enough).

**Stage 1 — demo (SHIPPED 2026-09-24, awaiting fills).**
`app/services/maker_rest_service.py` runs the rest/replace loop off the demo
tick behind `AEGIS_MAKER_ENTRY=1`: one rest per symbol, post-only at the
verdict's level through the risk-gated manager, fill detection via the demo
recorder's position poll, take-if-crossed at 0.25R beyond the level (cancel +
taker fallback, never chase), and a 12-tick timeout cancel. Every transition
lands in `data/execution/maker_events.jsonl` (REST_PLACED / REST_FILLED /
REST_CANCELLED_CROSSED / REST_CANCELLED_TIMEOUT / TAKER_FALLBACK /
MISSED_OPPORTUNITY), with `intended_entry_price` on fills (also the A5
slippage seam). Read the evidence with
`python -m tools.maker_trial_report` (`--with-candles` adds the adverse
selection section). Per strategy, require
**≥ 30 filled rests** before any verdict — that is the same MINIMUM_SAMPLE
discipline the rest of the system uses, and at the measured ~9 rows/week the
honest expectation is two-three months unless demo uptime improves.

**Stage 2 — cost model.** With a measured fill rate `p_f` per strategy,
encode it in the backtest as `maker_probability`: expected entry fee =
`p_f · maker_fee + (1 − p_f) · taker_fee`, with the missed-opportunity cost
subtracted from expectancy. Only then do backtest verdicts include the lever.

## Pre-registered decision rules

| Outcome after ≥ 30 filled rests | Verdict |
| --- | --- |
| Fill rate ≥ 50% AND adverse selection not worse than taker by > 20% of the fee saving | **PROMOTE** — maker entries become the default at qualifying levels (FVG/Pullback/Order Block), taker everywhere else. |
| Fill rate ≥ 50% AND adverse selection eats the saving | **REVERT** — take-if-crossed stays; the lever is a research note, not a cost-model change. |
| Fill rate < 25% | **DROP** the level families that never fill; keep the verdict module only as a diagnostic. |
| Mixed by strategy | Promote per strategy, never globally — the roster is not one system. |

Kill criteria, in the standing form: *if demonstrated net expectancy of maker
entries falls below the taker path's for 30 consecutive fills, the lever is
retired for that cell and the reason is written into `Decisions.md`.*

## Stage 2 pre-computed (2026-10-02) — the thresholds, before waiting for fills

Stage 2 says to encode a measured `p_f` once the demo has produced
fills. That was going to cost "two-three months" of uptime (we have 1
maker event on record). Before waiting, the same question was asked
**analytically** over the 423 per-trade records the last round already
wrote (`trade_summaries` in `data/backtests/*_latest.json`):
`backtesting/maker_model.py` + `python -m tools/maker_sweep`.

No backtest was re-run and no RNG is involved — every trade is a real
one, re-costed under a stated assumption. Re-costing at taker
reproduces the engine's recorded fees to 0.000e+00 across all 106 SOL
scalp trades, so the comparison is apples-to-apples.

### Two missed-rest policies, very different economics

The doc's policy is **take-if-crossed**: a crossed level cancels the
rest and takes at market. Under that policy the entry fee is a convex
blend of maker and taker, so expectancy rises monotonically with the
fill rate and can **never** be worse than always-taker. The fee
question is therefore settled — the only open question is adverse
selection, which is exactly what Stage 1 measures.

`maker_only` (miss = lost trade) is the pessimistic bound, and it is
brutal: the profitable cells need **62-95% fill rates** just to match
always-taking, because a missed winner is forgone profit, not a saved
fee. Against the doc's PROMOTE gate of fill rate >= 50%, almost nothing
qualifies:

| Cell | parity fill rate (maker_only) |
|---|---|
| BTC Donchian Breakout | 51.2% (n=7, no verdict) |
| ETH ADX Pullback | 80.4-81.0% (n=10, no verdict) |
| Order Block (SOL) | 76.4% (n=14, no verdict) |
| Donchian Breakout (DOGE swing) | 77.8-88.8% (n=32/44) |
| Order Block (DOGE swing) | 82.5% (n=27) |
| MACD Momentum (SOL scalp) | 89.5-94.3% (n=41/19) |

### What the ceiling looks like (p_fill = 1, take_if_crossed)

| Leg | always-taker | maker ceiling | uplift |
|---|---|---|---|
| SOLUSD_SCALP | +9.41 | **+14.32** | +52% |
| DOGEUSD_SWING | +3.00 | **+4.26** | +42% |
| ETHUSD_SCALP | +0.84 | **+1.35** | +62% (n=11, no verdict) |

### The finding that matters most

**No cell flips sign on maker fees alone.** These stay negative even at
a 100% fill rate:

`BTCUSD_SCALP`, `BTCUSD_SWING`, `DOGEUSD_SCALP`, `ETHUSD_SCALP`->n/a,
`ETHUSD_SWING`, `SOLUSD_SWING`

A maker-filled trade on those legs is itself unprofitable. **They need a
better signal, not cheaper fees.** The fee wall is not the binding
constraint there — it never was, and no amount of demo uptime would
have changed that.

### Limitation, stated plainly

The sweep credits the **fee discount only**. A maker fill also enters at
the limit price rather than the chased market price, which improves R
and would *lower* every threshold above; against that sits adverse
selection, which cannot be measured without a real book. So the parity
rates are the bar to beat **before** price improvement, not after.

### Consequence for the trial

Stage 1 demo measurement is still worth running, but its scope is now
narrow and known: **adverse selection on three profitable cells**
(SOL scalp, DOGE swing, ETH scalp). It is not worth running to discover
that fee savings rescue the losing legs — the arithmetic already rules
that out. Promote per strategy, never globally, as the doc requires.

## Honest caveats

- Testnet fills are not real-book fills. Stage 1 can prove mechanics and
  measure an upper bound on fill rate; the adverse-selection part is only
  meaningful on a real book, so Stage 2 keeps a taker fallback until the
  live sample says otherwise.
- The 1.5 ATR geometry cap came from the module's own reasoning, not from
  data. Stage 0 is what tests it.
- The fee saving is per side and small in absolute terms (~0.07% of notional).
  It matters because the rounds' fee drag is the dominant cost term at 20-30
  trades per 100k candles — not because 0.07% is large on its own.

## Stage 1 implemented + the fee floor measured (2026-10-03)

The trial's machinery is now built and the fee-side question is answered
analytically. The adverse-selection question still needs demo uptime —
nothing below changes that — but everything that could be settled without
a book has been.

### The maker-aware fee floor

`decision/risk/fee_wall.py` now prices an entry leg instead of assuming
taker. The floor is the **expected** round trip at a stated fill
probability `p`:

```
round_trip = p * maker + (1 - p) * taker  +  taker     (exit is always taker)
floor      = round_trip / FEE_TO_RISK_MAX

p=0.00 -> 0.4720%   (identical to the legacy wall, byte-for-byte)
p=0.50 -> 0.4012%
p=0.70 -> 0.3729%
p=1.00 -> 0.3304%
```

Two naive alternatives are both wrong, and the reasons are load-bearing:

- `2 × maker` = 0.1888% prices the **exit** as maker. A stop and a target
  are both marketable, so an exit is always a taker fill. The honest
  maker-*entry* floor is `(maker + taker) / FEE_TO_RISK_MAX` = 0.3304%.
- Pricing the rest at p=1.0 presumes the rest **filled as maker**. Under
  take-if-crossed, a crossed rest is cancelled and taken at taker. Admitting
  geometry at p=1.0 admits trades that can pay 0.357 of risk against a
  0.25 budget — the wall inverted.

This is the arithmetic behind `maker_recost.py:117`, which still uses
`2 * MAKER` and understates its own floor by 42.9%. Not fixed — not my
file, and it carries its own test.

Enabled by `AEGIS_MAKER_FILL_PROBABILITY`. **Unset, nothing changes**: the
floor is the taker floor, `_maker_stop_floor()` returns `(None, None)`, and
every stop is byte-identical to before. Backtests are excluded on purpose —
`backtesting/cost_model.py` owns fills per trade.

### Which extra trades it admits

`tools/maker_floor_ab.py` over `tools/maker_candidate_replay.py`, which
drives the real strategy roster across the real candle archive (4 symbols x
2 modes, 269 real candidates in the run below):

| p | floor | honored | extra trades admitted | fill rate demanded |
|---|---|---|---|---|
| 0.50 | 0.4012% | 154 | **+26** | 41.9–47.5% |
| 0.70 | 0.3729% | 170 | **+42** | **42.2–66.1%** |
| 1.00 | 0.3304% | 194 | **+66** | **93.8–98.3%** |

> **These counts are one run, not a fixed property.** The roster gates
> (`is_strategy_enabled`) read live config and the nightly pause set, so
> the candidate population moves as other threads edit configuration —
> repeated identical runs have produced 269, 268 and 299 candidates, with
> the extra-trade count moving with it. The *shape* is stable (a lower `p`
> admits more trades and demands more fills, and nothing at p=1.0 is
> payable below a ~94% fill rate); the absolute counts are not. Re-run
> `tools/maker_floor_ab.py` for a current figure.

The band is genuinely populated because the strategies' own floor is
`MIN_STOP_FRACTION = 0.0025` — *below* even the maker-entry floor — so
`decision_engine.py:536` really is the binding gate. (The archive-wide
figure of 662/662 trades above the taker floor is measured on trades that
already got through, so it says nothing about what a floor change admits.)

**`required_fill_probability()` is the number to watch.** It inverts the
floor and asks what fill rate each geometry demands. Asking a maker-admitted
trade whether it clears the *taker* wall is false by construction and is not
a measurement — the report that prints that column is quoting the floor back
at itself.

### The 30-fill gate

`decision/maker_trial.py` implements the pre-registered rule above, gated on
**30 *filled* rests** per strategy. Placed rests are cheap and passive — the
system can bank thousands of timeouts without learning anything — so fills
are the only denominator that carries information. Until a cell reaches 30
fills it returns `SUPPRESSED` and no rate is promoted as a verdict.

> **Interpretation flagged, not hidden.** The pre-registered rule above reads
> "adverse selection not worse than taker by > 20% of the fee saving". That
> compares an ATR-denominated move to a fee fraction, which is dimensional.
> It is encoded as `mean adverse move <= 0.25 ATR`. The constant was fixed
> **before** any fill data exists and is named in the module; if the trial
> later shows it is the wrong threshold, it is changed once, in writing, and
> the earlier results are reported against both.

### Live dashboard

`tools/maker_dashboard.py --watch --interval 5` reads the same event log as
the terminal panel but is a standalone tool — `app/widgets/terminal/maker_panel.py`
is owned by another thread and is deliberately not reused. It prints fill
rate, adverse selection and realized fee drag side by side, because any two
of those can look good while the third is a disaster: a 90% fill rate with
0.8 ATR of adverse movement is losing money and the fill rate is hiding it.

### Current state

`data/execution/maker_events.jsonl` holds **1 rest, 0 fills**. Every
strategy reports `SUPPRESSED`. That is the gate working, not a failure to
run — no verdict has been earned and none is issued.

### Interaction: `AEGIS_FEE_DISCOUNT`

`config/instruments.py` gained `fee_discount()` (added 2026-10-03, another
thread), applied *inside* `fee_rate()`. The maker-aware floor composes with
it correctly — the floors scale proportionally, because the floor is
`round_trip / FEE_TO_RISK_MAX` and the discount scales the whole round trip:

| env | taker floor | maker-entry floor | clamped taker stop (rounded up to 0.01%) |
|---|---|---|---|
| unset (list) | 0.4720% | 0.3304% | 0.4800% |
| `AEGIS_FEE_DISCOUNT=0.25` | 0.3540% | 0.2478% | 0.3600% |

The third column is what the geometry modules actually clamp to:
`scalp_geometry.MIN_VIABLE_STOP_FRACTION` and its swing twin are derived
from `min_stop_fraction()` and rounded **UP** to a whole 0.01% of price,
never down. A stop placed at exactly the floor leaves `clears_fee_wall`
comparing floats at equality, where a one-ulp overshoot reads as "over
the wall" and refuses the trade the clamp exists to save.

Worth stating plainly, though: **a fee discount does not make the maker
lever more valuable.** It lowers every floor, so every strategy relaxes,
maker-admitted or not. It reduces the absolute drag without changing which
strategy is profitable — and this doc's own finding stands unchanged, that
the losing cells (BTC/ETH/DOGE-SCALP/SOL-SWING) need a better signal rather
than cheaper fees. What the discount *does* change is how many trades sit in
the band the maker floor moves, so any measurement taken at one discount
level does not transfer to another.

**How large a discount the reversion ports would actually need.** They
are refused by the wall, not by their filters: their 5m-ATR stops are
~0.1% of price against the 0.472% the taker floor demands. Closing that
gap takes `0.00472 x (1 - d) <= 0.0010`, i.e. **d = 78.8%** — a ~4.7x
cheaper tier. The account's measured evidence is "Fees Discount" ~INR 250
/ "Fees Saved" ~INR 257 over 140 trades: real, and an amount rather than a
rate, so nowhere near a 78.8%-class tier. No reversion-port verdict
should be reopened on the strength of that figure.
