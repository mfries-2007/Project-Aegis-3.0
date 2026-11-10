# Go-live plan: $1 → $2 in a week (2026-11-04)

**Revised answer (see section 1B): the maximum measured chance is 43%,
not 32.1%.** A search for the high-winrate/high-frequency book the
earlier draft said did not exist found one — 81.2% winrate on 800
held-out trades at 31 trades/week — and it lifts the sprint ceiling to
43%, confirmed by counting actual win streaks rather than extrapolating.

**80% is impossible, and section 1C proves it rather than asserting it:**
for any system whose trades have expectation ≤ 0 the doubling probability
can never exceed 50% (optional stopping), and the edge needed to break
that wall is 4.4x anything in the archive.

It is still **not executable in this system**: every book reaching that
number risks 99-100% of the balance per trade, and the platform refuses
anything above 5% (section 2). Under the 5% cap the best chance the code
will actually run is about **1 in 427,000**, and the realistic best week
is **+6%** (to $1.062).

---

## 1. The arithmetic ceiling (if the risk guard did not exist)

Measured from archived trades — 15m book 327 trades / 70.64% winrate,
1h book 106 trades / 81.13%, both exiting at exactly +0.400% or −1.200%
(231 TP / 96 SL and 86 TP / 20 SL, no time exits). One lot is $1.62 of
notional; a 1.2% stop plus 0.0525% cost risks $0.020291 per lot.

`tools/xrp_double_ceiling.py` — closed form, exact dynamic program over
the dollar balance, and a 20,000-path Monte Carlo of the DP's own policy
(DP ≈ MC on every book: 35.2/35.6, 42.2/42.0, 55.0/55.2):

| book | winrate | tr/wk | wins | lev | P(win) | P(3+ trades/wk) | **P(double)** | EV |
|---|---|---|---|---|---|---|---|---|
| 15m swing | 70.6% | 5.5 | 3 | 78x | 35.2% | 91.2% | **32.1%** | −$0.275 |
| 5m micro | 78.3% | 5.1 | 4 | 146x | 42.2% | 74.9% | 31.6% | −$0.154 |
| 1h swing | 81.1% | 1.9 | 3 | 78x | 55.0% | 29.6% | 16.3% | **+$0.099** |
| 1m micro | 75.2% | 3.0 | 4 | 131x | 37.9% | 35.3% | 13.4% | −$0.257 |

Why four books were not the answer: at the exchange's 100x maximum, two
wins give `1.3475² = 1.82×`, short of 2× — so **three trades is the
absolute floor** and every valid plan is "three wins or nothing". The
32.1% row was not the ceiling of the *system*, only of these four books:
it is `p³` at p = 70.6%. A book with a higher hit rate reaches higher,
which section 1B then found.

## 1B. The 81%-at-15m book: found, and the ceiling revised to 43%

`tools/xrp_edge_search.py` sweeps entry logic and geometry on the XRP
archive — RSI(2) ∈ {2,5,10}, stretch ∈ {0.6,0.8,1.0,1.2} ATR, TP/SL as
ATR multiples, ADX ≤ 28 — with signal on close, fill at next open, stop
checked before target, one position at a time, 2-bar cooldown, and a
60/40 in-sample / held-out split.

**Result 1 — no edge at short horizons.** 0 of 384 configurations
cleared breakeven in-sample and held it out-of-sample (best −0.0205%
per trade on 15m, −0.0176% on 5m). In every cell the winrate sits 2-5pp
*below* its own breakeven.

**Result 2 — winrate is not the thing to optimise.** The exact profile
requested does exist: **92.3% winrate at 10.2 trades/week** on 15m
(RSI2 ≤ 5, stretch 0.6, TP 0.5% / SL 6%), and it holds out-of-sample at
**92.4%** over 452 trades. It still loses money, because that geometry's
breakeven is 94.4%. Winrate is bought with the reward:risk ratio, so it
rises with the breakeven beside it. The 1h book is special only because
its 81.13% beat its own 78.28% breakeven by +2.85pp — a real edge that
does not transfer to 15m or 5m.

**Result 3 — but for a sprint, p^k is what matters, and high-p books do
lift it.** Best measured configurations, $1 account, whole lots:

| config (15m) | p | tr/wk | lots | lev | win | loss | wins | P(win sprint) | OOS p | **OOS P** |
|---|---|---|---|---|---|---|---|---|---|---|
| RSI10, str0.8, TP1.25/SL4 | 74.5% | 21.0 | 37 | 60x | +26.9% | −99.3% | 3 | 41.3% | 75.6% | **43.2%** |
| RSI10, str0.6, TP0.75/SL3 | 80.2% | 31.4 | 50 | 81x | +19.7% | −100% | 4 | 41.4% | 81.2% | **43.6%** |
| RSI10, str0.8, TP0.75/SL4 | 83.1% | 27.6 | 37 | 60x | +14.9% | −99.3% | 5 | 39.7% | 84.1% | 42.0% |

**Result 4 — the p^k figure was verified by counting streaks, not by
extrapolating.** On the held-out window, windows of 3 consecutive wins
were **43.0%** empirically against p³ = 43.2%, and windows of 4 were
**43.2%** against 43.6%. P(win | previous win) is 75.4% versus P(win)
75.6%, so trades are not clustered and the multiplication is legitimate.

**So the honest ceiling is 41-43%, with a ~99% loss on any miss**, and
both leading configurations still have negative expectation (−0.037%
and −0.066% per trade). It is a lottery with better odds than 32%, not a
strategy: it wins 43% of the time and pays for that by emptying the
account the other 57%.

## 1C. Why 80% is impossible, not just unachieved

The question was whether some combination of filters, entries and geometry
makes doubling 80% likely inside a week. It cannot, and the reason is a
theorem rather than a failed search.

**The 50% wall.** If every trade has expectation ≤ 0, the balance is a
supermartingale. Stop it at the first time it hits ruin (0) or target
(2). Then `E[B_T] ≤ B_0 = 1`, while `B_T ≥ 2` on success, so `2q ≤ 1` and
**q ≤ 50%**. That holds for every filter, every entry, every sizing rule
and every timeframe at once. No amount of searching breaks it — the only
way past it is a genuinely positive per-trade edge, which no book in this
archive has except the 1h swing (and that one is too slow to double in a
week: 1.9 trades/week, `P = 0%`).

`tools/xrp_double_bound.py` verifies this: fair books priced exactly at
their breakeven land on 50.00% and never above, and the measured books
with their costs included score 0-44.4%.

**What 80% would require**, from the same dynamic program (best possible
sizing, ruin absorbing, 7-day trade budget):

| trades/week | reward:risk | required win rate | breakeven | edge needed |
|---|---|---|---|---|
| 2 | 0.50 | 89.4% | 66.7% | **+22.8pp** |
| 6 | 0.50 | 82.2% | 66.7% | **+15.6pp** |
| 21 | 0.50 | 75.1% | 66.7% | **+8.5pp** |
| 31 | 0.25 | 85.7% | 80.0% | **+5.7pp** |
| 31 | 1.00 | 57.7% | 50.0% | **+7.7pp** |

At 31 trades/week it needs **+5.7pp of edge**. The best edge in a book
fast enough to double in 7 days is **−2.34pp**. The shortfall is 8.1pp,
about 4.4x the edge that exists anywhere in the archive.

**The search that tried anyway.** `tools/xrp_filter_lab.py` added filters
that had never been tested — session of day (Asia/London/US), volatility
percentile (`quiet`/`wild`), volume expansion, and 4h slope alignment —
and two new strategy families, Donchian breakout with and without trend
confirmation, and EMA20 reclaim. 61 filter x family x geometry books were
run in both windows:

- **0 of 61 were positive in-sample and out-of-sample.**
- The best held-out book (EMA reclaim, volume expansion, 1.25/4.0 ATR)
  made **+0.257%/trade held-out from −0.240%/trade in-sample** — a sign
  flip between windows, which is noise, not edge.
- The best held-out edge anywhere was **+3.80pp**, on that same
  sign-flipped book, and still short of +5.7pp.

**The best-case hypothetical.** Take the one real edge (+2.85pp) and give
it the 81% book's frequency — 16x its actual rate — while assuming the
edge does not decay. It still only reaches:

| trades/week | 2 (actual) | 4 | 6 | 10 | 21 | 31 |
|---|---|---|---|---|---|---|
| P(double in 7d) | 0.0% | 53.4% | 55.1% | 57.9% | 62.2% | **64.9%** |

So even the impossible best case lands at 65%, not 80%. 80% would need
the measured edge roughly doubled *and* the frequency multiplied by
twelve, simultaneously, and stably out-of-sample.

Conclusion: **80% is not a search problem. It is above the theoretical
ceiling for a zero-edge system and above the best-case for the only edge
this archive contains.** The honest maximum remains 43-44%.

## 1D. Twelve published internet rules, and the random-entry control

`tools/xrp_internet_rules.py` implements the most widely published rules
with their canonical parameters, on 15m, 1h and 4h, three geometries
each — 54 books in both windows:

| rule | source parameters |
|---|---|
| BB lower fade + RSI | BB 20/2, RSI14 < 30, price > EMA200 |
| BB upper breakout | close > upper band, ADX(14) > 20 |
| Keltner breakout | EMA20 ± 2 ATR |
| MACD cross | 12 / 26 / 9 |
| EMA cross | 50 / 200 |
| SuperTrend flip | 10 / 3 |
| Stochastic cross | 14, 20 / 80 |
| Williams %R cross | 14, −80 / −20 |
| CCI cross | 20, ±100 |
| Donchian breakout | 20-bar channel |
| Turtle breakout | 55-bar channel |
| VWAP reversion | 1.5% from session VWAP, RSI 30-40 |

Result: **0 of 54 positive in both windows.** Only 3 were positive
held-out, and every one of those was negative in-sample (-0.008%,
-0.023%, -0.026%) — the same sign flip as everywhere else.

**The random-entry control settles it.** For the three held-out winners,
300 random-entry runs were made on the same window with the same trade
count, geometry and cost:

| book | rule EV | random median | random 95th pct | rule's percentile |
|---|---|---|---|---|
| BB breakout + ADX>20 1.25/4.0 | +0.0262% | -0.0698% | +0.0393% | 91.7% |
| VWAP reversion 0.75/3.0 | +0.0171% | -0.0502% | +0.0255% | 92.0% |
| VWAP reversion 0.5/2.0 | +0.0026% | -0.0561% | +0.0042% | 94.0% |

All three sit at the 92-94th percentile — high, but **under the 95% bar**,
which means their result is indistinguishable from picking entries at
random. Note the random median is around -0.05%, i.e. random entries lose
about what every strategy here loses: the loss is the cost model and the
geometry, not bad entries.

This matches an independent eight-timeframe study of the same indicator
families, which found them losing on 1m-1h bars and positive only on 4h.
XRP at 4h is consistent with that, but 4h cannot produce a weekly double:
too few trades.

**Running total: 499 configurations tested (384 geometry/entry grid, 61
new filters and families, 54 published rules), zero survivors.** Nothing
was applied to the playground, because applying any of them would be
deploying noise. The gate for applying a strategy is now explicit: beaten
breakeven in both windows *and* above the 95th percentile of random
entries. No candidate has ever cleared it.

## 2. The blocker: the platform will not size that

`risk/risk_engine.py:calculate_position_size` refuses outright:

```python
if risk_per_trade_pct <= 0 or risk_per_trade_pct > 0.05:
    raise RiskViolation("... above 5% is not a defensible per-trade risk")
```

The limit is a literal, not a knob, and the live path goes through it —
`execution/risk_gate.py:438` sizes every real order this way, and
`tests/test_risk_engine.py:40` asserts that 10% risk is "refused
outright". The only fallback is a 1-lot one for **testnet**, explicitly
documented as never applying to live.

The 43% plans in section 1B need **99-100% of the balance risked per
trade** at 60-81x — roughly **20x the permitted amount**. So they are
blocked by exactly the same guard, only harder.

The maximum risk per trade is 5%, which caps leverage at ~4x — and
**raising capital does not fix it**, because at a fixed 5% risk the lot
count scales with the balance while leverage saturates at 4.17x:

| balance | max lots at 5% | leverage | doubling (1h book) |
|---|---|---|---|
| $1 | 2 | 3.24x | 547 trades ≈ **5.5 years** |
| $10 | 25 | 4.05x | 457 ≈ 4.6 years |
| $1,000 | 2,572 | 4.17x | 448 ≈ 4.5 years |

## 3. What is actually achievable

At $1 the engine sizes **2 lots (3.24x)**: a win is **+1.13%**, a loss is
**−4.06%**. Doubling then needs **62 consecutive wins**:

- P(62 straight) on the 1h book = **2.3 × 10⁻⁶**, about **1 in 427,000**
- P(62 straight) on the 15m book = **4.4 × 10⁻¹⁰**

Best possible week if *every* trade wins, which is the physical maximum:

- 1h book, 1.9 trades/wk → **+2.14%**, to $1.021 (all-win chance 65.8%)
- 15m book, 5.5 trades/wk → **+6.19%**, to $1.062 (all-win chance 14.8%)

The 15m book also has negative expectation (−0.1096%/trade), so its +6%
is the best case of a losing proposition. The **1h book is the only
positive-EV book** (+0.0578%/trade net, 81.13% vs 78.28% breakeven) and
is the only one that should be run live.

## 4. The plan this supports

**Run the 1h swing book at the engine's 5% risk cap.** At $1 that is 2
lots, 3.24x, +1.13%/−4.06% per trade, 1.9 trades/week, positive
expectation, no single trade able to wipe the account (ruin needs 11
consecutive losses; the measured book never produced more than 3).

Accept the honest time scale: **~5 years to double at $1**, improving to
~4.5 years once granularity stops binding. Compounding is the only
mechanism in this system that reaches $2, and it reaches it slowly.

**Do not enable the micro strategy.** It is registered but deliberately
disabled: 24 of 24 configurations were negative out-of-sample (best
in-sample 83.8%/+0.0619% → held-out 74.5%/−0.0434%).

**Do not raise the 5% guard to chase the 32.1%.** That path needs 97%
risk; it is two deliberate safety decisions (the engine's cap and the
94%-loss stop) standing between this code and a 68% chance of a zeroed
account. Removing them is a decision for you to make explicitly, in code,
with the numbers in section 1 in front of you — not something to slip in
as configuration.

## 5. Runbook

1. **DEMO first** (real prices, broker test funds). The 1-lot testnet
   fallback in `risk_gate.py` exists precisely because a small balance
   gets refused at pure risk sizing — confirm the live branch still
   sizes 2 lots at $1 rather than falling back.
2. **Set risk to 5% explicitly.** The live default is 1%
   (`execution/order_manager.py`: `risk_per_trade_pct = 0.01`), and at $1
   a 1% budget is $0.01 against a $0.01944 per-lot stop — that floors to
   **0 lots and raises `RiskViolation` on every trade**. 5% is the only
   setting at which a $1 account trades at all.
3. **Confirm the emitted size** is 2 lots before arming live. 1 lot
   halves the growth rate; 3 lots risks 6.1% and violates the cap.
3. **Kill switch** via `execution_safety_service` is checked at startup
   and survives restarts — verify it before the first order.
4. **Stop rule:** the 1h book's edge is +0.0578%/trade with fees already
   41% of gross. If live fills come in worse than modelled (maker legs
   turning into taker legs alone costs 0.0525% → 0.09% and erases the
   edge), stop rather than average down.

## 6. What I did not do

No order was placed, no mode was flipped to live, no risk guard was
changed. The three things needed to answer honestly are now measured:
the exact ceiling (43%, up from 32.1%), whether the system can execute
it (it cannot — 20x over the risk cap), and what it can execute instead
(~5 years of compounding at 5% risk).

The search also settled the original question directly: the 81% book at
15m frequency exists and holds out-of-sample, so the earlier claim that
it "does not exist in this repo" was wrong — but it arrives with a 94.4%
breakeven when taken as a 92% book, or a 99% wipe per trade when taken as
a 43% sprint. Frequency and winrate were never the scarce resource. The
edge was, and it is only present at 1h.
