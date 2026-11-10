# $1 → $2 in a week: viability, and a from-scratch micro book (2026-11-04)

Two things were asked: can a live $1 account double in seven days, and
build a strategy + filters from scratch for one symbol and one mode.

**Verdict, stated first: doubling $1 in a week is not viable.** It is
arithmetically possible only at leverage where a single loss ends the
account, and the from-scratch micro book built to attack the problem
failed its held-out window at all 24 selectivity settings. The measured
path is ~10%/yr at a survivable size, which doubles $1 in roughly seven
years. Everything below is the number behind that.

---

## 1. The arithmetic of doubling

Measured inputs (400 days of XRP 1h, 106 trades): **81.13% winrate**, and
after the 0.04% fee plus ~0.0125% spread the breakeven winrate is
**78.28%**. `tools/xrp_week_double.py`:

| leverage | win move | loss move | wins needed to 2x | one loss is |
|---|---|---|---|---|
| 1x | +0.35% | −1.25% | 200 | −1% |
| 5x | +1.74% | −6.26% | 41 | −6% |
| 10x | +3.47% | −12.53% | 21 | −13% |
| 20x | +6.95% | −25.05% | 11 | −25% |
| 40x | +13.90% | −50.10% | 6 | −50% |
| 60x | +20.85% | −75.15% | 4 | −75% |
| 80x | +27.80% | **−100.20%** | 3 | **ruin** |

Doubling needs three consecutive wins at 80x — and at 80x the stop is
wider than the account, so **one losing trade is total loss**. The book
loses 19% of the time.

Simulated weeks (20,000 $1 accounts per row):

| tf | trades/wk | 10x | 20x | 40x | 60x | 80x |
|---|---|---|---|---|---|---|
| 1h | 1.9 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% (18.7% wiped) |
| 15m | 5.5 | 0.0% | 0.0% | 0.0% | 43.3% | 53.6% (46.4% wiped) |
| 5m | 16.5 | 0.0% | 18.7% | 39.6% | 49.1% | 53.6% (46.4% wiped) |
| 1m | 80.0 | 33.2% | **56.0%** | 59.0% | 56.2% | 53.6% (46.4% wiped) |

*(median final balance at 1m/20x: $2.014)*

The 1h book — the only measured one — **cannot double in a week at any
leverage**: it only gets ~1.9 trades, and 60x produces a median of $1.208.
Every row that reaches $2 also has a ~46% chance of finishing at zero.

The seductive row is 1m at 20x: 56% reach $2 and 0% wiped. It assumes an
**81% winrate at 1m frequency** — which is precisely what the new micro
book was built to test, and it measured **75.2%**. The row is void.

The cleanest way to say it: the leverage at which one loss stops being
survivable is `1/(SL + cost)` = **79.8x**. Doubling in a week needs ~80x.
The two numbers are the same number.

---

## 2. The from-scratch micro book

One symbol (`XRPUSD`), one mode (`MICRO`), nothing borrowed from the swing
book except the tick/fee constants.

| file | role |
|---|---|
| `strategy/xrp_micro/micro_reversion.py` | the strategy |
| `filters/xrp_micro/admission.py` | cost floor, lot math, margin, admission |
| `filters/xrp_micro/regime.py` | volatility regime, flatness, session |
| `filters/xrp_micro/knobs.py` | per-round env override contract |
| `tools/xrp_micro_lab.py` | replay, selectivity sweep, held-out split |
| `tools/xrp_week_double.py` | the doubling arithmetic |

**Thesis.** On a minute chart a deviation from the mean is mostly
microstructure noise: one seller clips the book, price gaps below the EMA,
liquidity refills it. That bounce is real but small — which is exactly why
it needs a sample rate the 1h book cannot reach, and why 106 trades/yr
cannot compound to anything.

**Entry (all must hold, evaluated on the bar close, filled next open):**
1. price ≥ 1.2 ATR from EMA(20) — a real flush, not noise
2. RSI(2) ≤ 10 (buy) / ≥ 90 (sell) — exhaustion
3. close at a fresh 10-bar low/high — the flush is *new*
4. ADX(14) ≤ 32 — not a trend, which would make the flush a continuation
5. volatility percentile between the 20th and 90th — not compressed, not panic
6. cooldown after an exit, so one flush is not counted four times

**Geometry.** Volatility-scaled (`TP = k×ATR`, `SL = 3k×ATR`) with a hard
**cost floor: the target must be ≥ 4× the 0.0525% round trip**, otherwise
`admission` refuses the trade outright. Below that no winrate saves the
book — the fee is the whole trade.

**Filters from scratch, and why they are filters not preferences:** a
target under the cost floor cannot pay, a panic tape does not revert, a
trending tape punishes fades, and the fee is charged per trade so
frequency only helps if each trade clears it with margin.

---

## 3. What it measured

### 5m — 415 days, 119,576 bars

| tp/sl (ATR) | trades | /yr | winrate | random-walk baseline | edge over random | breakeven | net/trade |
|---|---|---|---|---|---|---|---|
| 1.0/3.0 | 304 | 267 | 78.3% | 75.0% | **+3.3pp** | 79.3% | −0.0156% |
| 1.0/2.0 | 306 | 269 | 71.2% | 66.6% | **+4.6pp** | 72.4% | −0.0158% |
| 1.0/4.0 | 302 | 265 | 82.8% | 80.0% | +2.8pp | 83.5% | −0.0143% |
| 2.0/6.0 | 645 | 567 | 75.0% | 75.0% | 0.0pp | 78.0% | −0.0542% |
| 3.0/9.0 | 579 | 509 | 71.3% | 75.0% | −3.7pp | 77.0% | −0.0649% |

### 1m — 404 days, 582,242 bars

| tp/sl (ATR) | trades | /yr | winrate | edge over random | breakeven | net/trade |
|---|---|---|---|---|---|---|
| 1.0/3.0 | 161 | 145 | 75.2% | +0.1pp | 80.2% | −0.0511% |
| 2.0/6.0 | 1801 | 1626 | 75.3% | +0.3pp | 79.5% | −0.0468% |
| 3.0/9.0 | 3345 | 3020 | 71.7% | −3.3pp | 79.0% | −0.0451% |

Two honest reads:

- **The signal is real but small.** At 5m it beats a zero-drift random
  walk by 3.3–4.6pp. The thesis is not nonsense; the microstructure bounce
  exists.
- **It is not big enough to pay the fee.** The breakeven winrate sits
  1.0–1.2pp above the measured winrate at every geometry. The gap is
  almost exactly the cost of the round trip expressed as a winrate: 0.0525%
  against a ~0.2–0.4% target is 4–6pp of winrate.
- **1m is worse, not better.** Its edge over random is ~0.1–0.3pp — at
  minute frequency the bounce is already arbitraged — while the fee is
  unchanged. More trades of a smaller edge is a faster bleed, which is the
  same lesson the 15m swing book taught at 288 trades/yr.

### The held-out test (the part that kills it)

60% in-sample selects the configuration, 40% held out judges it —
24 selectivity settings (stretch × RSI × regime), two geometries:

| best in-sample | in-sample | held out |
|---|---|---|
| 5m, 1.0/3.0 ATR, stretch 1.2, RSI 5/95, EXPANDED | 111 trades, **83.8% WR, +0.0619%/trade** | 106 trades, **74.5% WR, −0.0434%/trade** |

**All 24 configurations were negative out-of-sample.** The in-sample
winner was a regime artefact: the first 60% of the archive (Sep 2025–May
2026) reverted; the held-out 40% (May–Nov 2026) did not. This is the
single most important number in the report, and it is why the strategy is
registered but **not enabled**.

---

## 4. What would actually be required

For a 1m book to double $1 in a week it needs, at 20x with 80 trades:

- **~5pp more winrate** than measured (80% vs 75%), or
- a **cost near zero** (maker rebate both legs), or
- a target **4–5x larger**, which cuts the trade count below the frequency
  the week requires.

None of the three exists in the current stack. The repo's best measured
book (1h swing, 81.1% at a 78.3% breakeven) has a **+2.9pp** margin, and
that margin buys ~10%/yr at 1.94% risk — $1 → $2 in about seven years.

### Where $1 can honestly go

| sizing | risk/trade | expected | drawdown | time $1→$2 |
|---|---|---|---|---|
| 1 lot (only sane size at $1) | 1.94% | ~10%/yr | 13% | ~7 years |
| 2% + 1-lot floor (from $2) | 2.0% | ~10–20%/yr | 13–22% | ~4–7 years |
| 5% + floor (from $5) | 5% | ~20%/yr | 22% | ~3.5 years |
| 10% (the ladder, not survivable) | 10% | ~50%/yr | 44% | ~1.5 years, 13.7% reach |
| **$1 → $2 in one week** | **~80x** | — | — | **~46% chance of zero** |

The last row is not a strategy. It is a single bet with a positive
expectation and a coin-flip median, and on a $1 balance the minimum lot,
the round trip at 80x (0.0525% of notional x 80 = **4.2% of the account
every trade**) and the stop that cannot be honoured inside the account
all land on the wrong side.

---

## 5. Recommendation

1. **Do not go live on a doubling plan.** The measured requirement is
   ~5pp of winrate that the book does not have.
2. **Keep the micro book off** until a held-out window is positive. The
   lab is pre-wired for that test: `python tools/xrp_micro_lab.py tune 5m`.
3. **If $1 must trade, one lot on the 1h swing book is the only size that
   survives** — 10%/yr, 13% drawdown, no stalls, no wipeouts.
4. **Fee structure is the highest-leverage change available.** The 5m
   book's breakeven is 79.3% *because of* the 0.0525% cost; remove it and
   breakeven falls to the pure geometry baseline of 75.0%, which the
   measured 78.3% clears by 3.3pp. A maker rebate is worth more than any
   filter in this repo.

## Reproducing

```bash
python tools/xrp_week_double.py data/reports/xrp_trades_1h_400.json
python tools/xrp_micro_lab.py 5m
python tools/xrp_micro_lab.py 1m
python tools/xrp_micro_lab.py tune 5m
```
