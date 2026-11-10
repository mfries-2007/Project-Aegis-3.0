# Self-sustaining $1 account — measured, not projected (2026-11-04)

Two questions, answered with numbers from this repository's own book:

1. Does XRP 15m have an edge once it is validated over 90 days and a year?
2. What does it take for a $1–2 balance to survive and slowly grow?

Short answer: **15m has no edge and is now rejected on a full year of data.
The 1h book has a small real edge, but at $1 the position-size ladder risks
~19% of the account per trade, and the sizing rule — not the signal — is
what decides whether the account lives.**

---

## 1. The backfill (the data blocker is gone)

The 15m series held only **61 days** (5,903 bars) while everything else was
richer, so every 15m claim was capped at two months.

| series | bars | span | days |
|---|---|---|---|
| 1m | 582,089 | 2025-09-26 → 2026-11-04 | 404 |
| 5m | 119,547 | 2025-09-15 → 2026-11-04 | 415 |
| 15m (before) | 5,903 | 2026-09-04 → 2026-11-04 | 61 |
| **15m (after)** | **39,848** | **2025-09-15 → 2026-11-04** | **415** |

(The live collector keeps appending to that last row; it read 39,856 bars
when checked immediately after the backfill, and the span is unchanged.)

`tools/backfill_xrp_15m.py` aggregates the 5m archive three bars at a time.
This is not an approximation: open = first open, high = max, low = min,
close = last close, volume = sum — the same 15m bar the venue would serve,
computed from the same OHLCV. Two safety rules:

- Existing collector bars always win; only missing timestamps are filled
  (33,945 inserted, 5,903 preserved).
- A bucket is only emitted when all three 5m bars exist, so a partial
  bucket cannot become a plausible-looking bar with the wrong high/low.

---

## 2. 15m verdict: no edge, at either horizon

Same geometry as the shipped 1h book (TP 0.40%, SL 1.20%, RSI 40/60,
ADX < 28, all regimes, maker/maker, compounding from $1):

| window | trades | winrate | breakeven | final | ruin |
|---|---|---|---|---|---|
| 90 days | 72 | 72.22% | 77.5% | $0.1282 (−87%) | 73.7% |
| **415 days (backfilled)** | **327** | **70.64%** | **77.5%** | **ruin at trade 48** | **97.4%** |

Per-trade edge at 15m is **−0.0696% of notional gross, −0.1096% net of the
0.04% round trip**. The deficit (−4.36pp of winrate) is larger, not smaller,
on the year — so the 61-day sample was optimistic, exactly as suspected.
The higher trade rate (288/yr vs 97/yr) makes this worse, because a
negative edge multiplied by more trades is a faster bleed.

**Conclusion: 15m stays out of the live book.** The backfill's value here
is proving the exclusion on a full year rather than assuming it.

---

## 3. The 1h book: real but thin edge

400 days, 106 trades, **81.13% winrate**:

- breakeven winrate at this geometry: **75.0%** before fees, **77.5%** after
- gross edge: **+0.0978% of notional per trade**
- round-trip fee: **0.0400% of notional** → **40.9% of the gross edge**
- net edge: **+0.0578% of notional per trade**

That is the entire engine: 5.8 basis points of notional per trade. Everything
below follows from how much notional the sizing rule puts behind it.

---

## 4. What $1 can actually carry (the real constraint)

`LOT_SIZE = 1.0` — one lot is 1 XRP ≈ $1.62 — and lots are **whole integers**.
So at a 1.20% stop, **one lot risks $0.0195 = 1.95% of a $1 account**, and
that floor cannot shrink when the balance falls.

The operator ladder asks for **10 lots** at a $1 balance: **19.4% risk per
trade**. Three stops in a row take more than half the account.

Minimum balance for a risk target to still buy ≥1 lot after a drawdown:

| risk target | 1x | 2x | 5x | 10x buffer |
|---|---|---|---|---|
| 1% | $1.94 | $3.88 | $9.71 | $19.42 |
| 2% | $0.97 | $1.94 | $4.86 | $9.71 |
| 5% | $0.39 | $0.78 | $1.94 | $3.88 |
| 10% | $0.19 | $0.39 | $0.97 | $1.94 |

Note the sub-dollar row: below **$0.97**, one lot alone risks more than 2%,
and below **$1.94** even a 1% target is unreachable. Risk targets below the
one-lot floor do not "size small" — they size **zero lots** and the account
stops trading, which is why the sweep below shows 100% "stalled" for
un-floored 1% and 2%.

---

## 5. Sizing sweep — same 106 trades, only the size changes

3,000 resampled 200-trade histories per row, compounding from $1:

| sizing | risk@$1 | wiped | stalled | median | p10 | p90 | medDD | reach $5 |
|---|---|---|---|---|---|---|---|---|
| ladder 10/40 | 19.42% | 0.0% | 19.0% | 1.769 | 0.088 | 3.865 | 75% | 4.0% |
| fixed 1 lot | 1.94% | 0.0% | 0.0% | 1.100 | 0.885 | 1.294 | 13% | 0.0% |
| risk 2% (no floor) | 2.00% | 0.0% | 100.0% | 1.001 | 0.991 | 1.015 | 0% | 0.0% |
| risk 2% + 1-lot floor | 2.00% | 0.0% | 0.0% | 1.100 | 0.885 | 1.309 | 13% | 0.0% |
| risk 5% + floor | 5.00% | 0.0% | 0.0% | 1.475 | 0.979 | 2.222 | 22% | 0.0% |
| risk 10% | 10.00% | 0.0% | 0.8% | 1.997 | 0.767 | 4.991 | 44% | 13.7% |

Read the ladder row carefully: it has the **highest median (1.77x)** and the
**only meaningful chance of reaching $5 (4%)** — and a **19% chance of simply
stopping**, a **75% median drawdown**, and a 10th percentile of **$0.09**.
It is a lottery ticket that pays off more often than not in median terms
while remaining fatal one time in five.

The 1-lot row is the only configuration that never stalls and never blows
up: **+10% per 200 trades, 13% max drawdown**.

---

## 6. The requirement, stated forwards

Per trade at risk `r`, a win pays `0.3333r`, a loss costs `r`, and the fee
costs `0.0333r`, so the account moves `r × (1.3333 × WR − 1.0333)`.
Inverting that for an annual target (97 trades/yr at 1h):

| risk/trade | 10%/yr | 20%/yr | 50%/yr | 100%/yr | breakeven |
|---|---|---|---|---|---|
| 2% (1 lot on $1) | 81.4% | 85.2% | 96.8% | impossible | 77.5% |
| 5% | 79.0% | 80.6% | 85.2% | 93.0% | 77.5% |
| 10% | 78.3% | 79.0% | 81.4% | 85.2% | 77.5% |

**Measured winrate: 81.1%.**

That single line explains the whole outcome:

- at **2% risk** (the safe row) the book's 81.1% buys about **10%/yr** — it
  sits exactly on the "10%/yr" requirement, i.e. $1 → $2 takes ~7 years;
- at **10% risk** the same 81.1% buys about **50%/yr in expectation**, which
  is what the 1.997 median above is showing — at the cost of a 44% median
  drawdown and a 10th percentile that is 23% *down*;
- nothing in this book reaches **100%/yr** at any survivable size. It would
  need ~85% winrate, and the closest measured figure anywhere in the repo
  is 88% on short gated windows that did not hold over the year.

---

## 7. So what keeps the system running on $1?

The measurements say the honest answer is a **sizing rule**, not a signal
tweak:

1. **The edge is real but 5.8bp per trade.** Do not confuse "81% winrate"
   with "profitable" — breakeven is 77.5% after fees, so there is 3.6pp of
   margin total. Fees consume 41% of the gross edge.
2. **The lot ladder is the ruin engine.** 10 lots on $1 is 19.4% risk per
   trade and a 19% chance of halting. It is the single largest determinant
   of survival in this entire study, and it is a config value.
3. **Risk-target sizing below ~$2 does not work at all** because one lot is
   already 1.95% of the account. A $1–2 account has exactly one honest
   size: **one lot**. That yields ~10%/yr with a 13% drawdown — slow, real,
   and survivable.
4. **$5 is where the ladder starts making sense**, because 40 lots at $5 is
   still 15.5% risk — meaning the ladder never actually de-risks. Risk-based
   sizing with a 1-lot floor is what fixes it; it needs $2–4 to be useful.
5. **Do not add trade frequency to fix a thin edge.** 15m has 3x the trades
   and a negative edge, which is 3x the bleed. Frequency multiplies the
   edge's sign, it does not improve it.

### Recommended operating point

| balance | sizing | expected | drawdown | stall risk |
|---|---|---|---|---|
| $1–2 | 1 lot (1.95%) | ~10%/yr | 13% | none |
| $2–5 | risk 2% + 1-lot floor | ~10–20%/yr | 13–22% | none |
| $5+ | risk 5% + floor | ~20%/yr | 22% | none |
| any | ladder 10/40 | ~50–100%/yr | 75% | 19% |

The ladder buys speed with a 1-in-5 chance of stopping permanently. The
risk-target rows buy survival with a 5–10 year path from $1 to $5.

---

## Reproducing

```bash
python tools/backfill_xrp_15m.py --dry-run           # what the backfill would insert
python tools/backfill_xrp_15m.py                     # write 15m from 5m

# one backtest, then any number of sizing questions from the cache
AEGIS_SIM_CACHE=data/reports/xrp_trades_1h_400.json \
  python tools/xrp_compounding_sim.py 1h 400 0

python tools/xrp_growth_requirement.py data/reports/xrp_trades_1h_400.json
python tools/xrp_growth_requirement.py data/reports/xrp_trades_15m_415.json
```

Guardrails built into the tools: a risk figure above 1 is read as a percent
(passing `5` meaning 500% silently pins every trade to the margin cap), and
"stalled" (cannot fund one lot) is counted separately from "wiped" (balance
to zero), because on a small balance those are opposite diagnoses.

Raw logs: `data/reports/xrp_15m_415d.log`, `xrp_risk_7.log` (ladder, 1h),
`xrp_growth_requirement_1h_400.log`, `xrp_growth_requirement_15m_415.log`.
