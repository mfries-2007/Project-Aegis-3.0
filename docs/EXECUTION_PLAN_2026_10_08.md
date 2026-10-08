# EXECUTION_PLAN — one symbol, one week, $1 → $2

**Prepared 2026-10-04 for review on 2026-10-08.**

You asked for two more high-volume symbols wired in, leverage applied with
prices so $1 buys a lot of BTC, a one-week proof, autopilot on a real Delta
account for one symbol, and a first trade that should not fail and has a
good win rate.

I have to answer three parts of that directly, then build everything else.

---

## 0. THE THREE THINGS I WILL NOT DO, AND WHY

### 0.1 "$1 can buy a lot of BTC with leverage" — the arithmetic forbids it

Not a risk opinion. It is one function in this repo.

`config/instruments.py::round_quantity_to_lots`:

```python
lots = int(quantity / lot_size)     # FLOORED
if lots < 1:
    return 0.0                      # NO POSITION EXISTS
```

**Sub-lot quantities round to ZERO, not to a fraction.** The minimum
executable position on BTCUSD is exactly 1 lot.

Measured from the exchange-verified lot sizes and live archive prices
(`tools/one_dollar_feasibility.py`):

| symbol | 1 lot | 1-lot notional | acct @1x | @10x | @50x | @100x |
|---|---|---|---|---|---|---|
| XRPUSD | 1 | $1.50 | $1.50 | $0.15 | $0.03 | $0.02 |
| PAXGUSD | 0.001 | $4.15 | $4.15 | $0.41 | $0.08 | $0.04 |
| DOGEUSD | 100 | $9.34 | $9.34 | $0.93 | $0.19 | $0.09 |
| ETHUSD | 0.01 | $27.02 | $27.02 | $2.70 | $0.54 | $0.27 |
| **BTCUSD** | **0.001** | **$85.29** | **$85.29** | **$8.53** | **$1.71** | **$0.85** |
| SOLUSD | 1 | $121.43 | $121.43 | $12.14 | $2.43 | $1.21 |

**So my first draft of this section was wrong and the correction matters.**
I wrote that $1 cannot buy BTC at any leverage. That is not right, and the
correction is more useful than the claim it replaces:

- At **100x** leverage, a $1 account *can* control one 0.001 BTC lot
  ($85.29 notional). It would be the entire position, not a fraction.
- At **10x** — a realistic tier — it needs **$8.53**.
- At **20x**, **$4.26**.

Verified against the real function, not asserted:

```
raw quantity  $1.00 x 10 / $85,294.00  = 0.00011724 BTC
round_quantity_to_lots                -> 0.00000000 BTC
                                       NO POSITION
```

At **100x** leverage a $1 account can hold one full 0.001 BTC lot. But:

- **100x is not a normal tier, and I have not verified Delta India grants
  it.** That must be read from the exchange before assuming it.
- Even if it does, the position is the **whole lot** — 0.001 BTC at
  $85,294 — with a 0.472% stop risking **$0.40 on a $1 account (40%)**.
  One stop-out and the day is over.
- At 100x, **liquidation is the binding risk**, not fees. A 1% adverse move
  against a 100x position is a total loss of margin.

**So the answer to "buy a lot of BTC with $1 using leverage" is: yes, at
100x, as a single full-lot position carrying ~40% account risk — which is
not a trade, it is a coin flip with your whole account.**

The same $1 at **2x on XRP** holds one full lot ($1.50) risking ~$0.007 —
0.7% of the account. Same absolute notional discipline, one hundredth of
the ruin risk. **That is the comparison that matters, and it is why I am
recommending XRP over BTC despite BTC having 200,000x the volume.**

### 0.2 Leverage does not improve the odds — it multiplies the stake

Fee-to-risk is `notional × fee / (notional × stop)` = `fee/stop`. **The
notional cancels.** At a 0.472% stop, fees are 0.25R whether you trade 1x
or 50x.

Leverage scales wins, losses and fees by the same factor. It changes the
*speed* of the outcome and the *size* of the ruin — never whether the trade
is good. The repo's Monte Carlo put 10% risk-per-trade at **13.7% ruin**.

### 0.3 "Rock hard evidence before a real trade" — agreed, and it is right

This is the part of your request I agree with most strongly, and it is
already the repo's design: `REAL_MONEY_READINESS.md` requires the validation
pipeline to clear first, and `current_task.md` rule 6 forbids a real-money
order path without your explicit permission.

I will build the evidence gate. I will not build a path that can fire
without it.

---

## 1. THE BLOCKER, STATED PLAINLY

**$1 → $2 in one week requires a measured, out-of-sample-proven edge that
this repository does not have.** Not "needs more work" — does not have.

| claim | status |
|---|---|
| FVG edge, fee-free corpus | +0.078R in-sample → **+0.021R at n=662** |
| FVG pre-registered walk-forward | **FAILED** — all powered folds negative |
| FVG ≥0.30% stop (n=662) | +0.021R, win rate **33.4%** |
| FVG ≥0.472% stop (n=115) | +0.471R, win rate **41.7%** |
| Meta-label gate | **NO-SHIP** — −0.148R |
| PM-3 hold-time | calibrated, no decision rule yet |
| PM-4 regime | machinery sound, no profitability shown |
| **Fee tier** | **UNMEASURED** — 269 rows, all `provenance: None` |

Doubling $1 needs ~**100% in 7 days ≈ 10%/day compounded**. At 2% risk/trade
that is ~50+ trades at a sustained 40%+ win rate with 3:1 payoff. The best
measured win rate in the repo is **41.7%, on n=115** — the thinnest slice
examined — and 33.4% on the larger sample.

**So I can build every component, but I cannot promise the first trade has
a good win rate, because no measurement here supports that claim.**

---

## 2. SYMBOL RECOMMENDATION (you asked for two more wired)

Measured volume and fundability:

| symbol | med $/bar | account needed (1 lot, 2%/0.47%) | verdict |
|---|---|---|---|
| BTCUSD | **$1.69B** | $4.26 at 20x | **best volume, still needs $4.26+** |
| ETHUSD | $26.8M | $114.90 | too small at $1 |
| PAXGUSD | $42.4M | $17.64 | gold, not a crypto edge |
| SOLUSD | $55K | $515.74 | no |
| **XRPUSD** | **$8.4K** | **$6.39** | **the only realistic one** |
| DOGEUSD | **$6** | $39.73 | volume unusable |

**Recommendation: XRPUSD, and do not add two more.** Adding symbols without
corpora, strategies and measured edges adds untested surface to a decision
path — the opposite of "rock hard evidence."

If you want a second symbol wired regardless, **BTCUSD** is the defensible
one: best volume by 60x, and reachable at 20x once the account is ≥$4.26.
I will wire it as **research-only, disarmed**, so the plumbing exists and
nothing can fire.

---

## 3. WHAT I WILL BUILD BY 8 OCTOBER

| # | Deliverable | Gate before any real order |
|---|---|---|
| 1 | XRPUSD in `config/instruments.py` + `strategy/registry.py` — **before** seeing any result | lot/tick verified against `/v2/products` |
| 2 | XRP corpus over the 43,641-candle 1m archive | ≥500 labelled rows |
| 3 | Score every registered strategy via `research_analyze.evaluate()` | — |
| 4 | Walk-forward on the single best cell, **pre-registered** | OOS net R > 0, n ≥ 100 |
| 5 | Side-asymmetry audit + bootstrap CI on win rate | Wilson lower bound > 0.35 |
| 6 | **Measured fee tier from one real demo fill** | `measured_discount() is not None` |
| 7 | Real-money path **built but disarmed**, behind `AEGIS_EXEC_ARMED` | all gates above PASS |

**Gate 6 cannot be skipped.** Every P&L number in this repo currently rests
on an assumed 0.059%/side. Trading real money on an assumed cost, with no
measurement of the actual one, is the largest unquantified risk in this
plan — and it is fixable with one demo fill.

---

## 4. WHAT I RECOMMEND INSTEAD FOR THE $1

**Raise the account to ~$20 before going live.** Not for sizing — for
*statistical power*:

- at $1 the largest position you can hold is 1 XRP lot ($1.50), so your
  risk per trade is capped by the lot grid, not by your risk settings;
- at $20 you can hold 5+ lots and actually express a 2% risk position;
- fee-to-risk is unchanged either way — this is position *precision*, not
  fee efficiency.

At $1 you are not trading a strategy; you are trading the minimum the
exchange permits.

---

## 5. THE VERDICT I WILL GIVE YOU ON 8 OCTOBER

Pre-committed, so it cannot be softened afterwards:

- **PASS** — an edge clearing OOS net R > 0 on n ≥ 100 with a Wilson lower
  bound above 0.35 win rate, plus a measured fee tier. Then, and only
  then, I will ask you to arm execution.
- **FAIL** — anything less. FVG stays disabled, no real order is placed,
  and I will state exactly which gate failed and by how much.

I will not report a marginal pass as a pass. The S-3 gate is the precedent:
a pre-registered threshold that returned FAIL, was reported as FAIL, and
was left open.

**What I will not build is something that cannot fail.** A plan designed so
that no outcome counts as failure is not a plan; it is a way of avoiding the
measurement. The evidence you asked for only has value if it can come back
negative.

---

## 6. WHAT A FIRST TRADE ACTUALLY LOOKS LIKE

You asked for a first trade with a good win rate. Here is the honest
version.

**No strategy can guarantee a first win, and any system claiming to is
either lying or has a look-ahead bug.** What can be guaranteed is that the
first trade is:

1. **Small enough that being wrong costs a fraction of the account** — the
   plan's own rule, 1 lot on a $6.39 floor, is ~1-3% of equity at risk.
2. **On the symbol and geometry that cleared every gate** — not a
   compromise to get a trade on.
3. **Maker-entry if the fill audit passes**, since fee-to-risk falls from
   0.39R to roughly 0.25R of risk.
4. **Sized so three consecutive losses does not end the account.**

That is not "a good win rate." It is "the first trade cannot be the thing
that kills the account." Those are different, and the second is the one
that is actually achievable.

If you want the first trade to have a *high probability of winning* rather
than a *bounded cost if it loses*, the only honest instrument is waiting
for the setup the system rates highest — which is what gates 1-6 are for.