# Funding plan — priced rungs, and the honest answer on 27 May

**Written 2026-10-14.** The ladder itself is machine-readable in
`data/funding_goal.json` (`rungs[]`), because the terminal panel reads it.
This file is the reasoning and the prices behind it.

Start equity: **$0.40** (`data/active_wallet.json`, "APPROVED TO TRADE").
Deadline: **2027-05-27** = 225 days = **7.39 months** from today.

## The rungs, priced

| # | Rung | Price | Cumulative | Multiple of $0.40 | Growth from prior level | Required to 27 May |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Trading capital floor | $20.00 | $20.00 | 50.0× | 50.0× | **+69.8%/month** |
| 2 | 8GB DDR3L-1600 SODIMM | $22.00 | $42.00 | 105.0× | 2.10× | **+87.7%/month** |
| 3 | Laptop clean + repaste | $65.00 | $107.00 | 267.5× | 2.55× | **+113.0%/month** |
| 4 | AI tokens, 1 month (Pro tier) | $20.00 | $127.00 | 317.5× | 1.19× | **+118.0%/month** |
| 5 | AI tokens, 1 month (heavy tier) | $100.00 | $227.00 | 567.5× | 1.79× | **+135.8%/month** |

Cheaper alternatives that do not change the ladder's order: rung 2 used
(~$15), rung 3 done by hand (~$25 in paste and tools).

### Where the prices come from

- **RAM.** One 8GB DDR3L-1600 (PC3-12800) 204-pin SODIMM: **$21.99** new
  (Timetec, Walmart), ~**$14.99** used (SK hynix, eBay — advertised, availability
  unverified). A 2×8GB kit is $38.99, but buy **one** module: Intel lists the
  i5-4200U at up to **16GB**, while HP's Pavilion 15-n service guide lists
  **12GB** on select models, so the second slot is not safe to assume.
- **Laptop service.** Fan/heatsink clean + thermal repaste: **$65** (Good Zone),
  $75 (TechDaddy), $100 (Alpha Geeks). Diagnostics run $0–$75 and are often
  credited. DIY: ~$8 for MX-4 4g plus ~$10–13 for a precision tool kit.
- **AI tokens.** Claude Pro $20/mo, ChatGPT Plus $20/mo, Copilot Pro $10/mo;
  heavy tiers $100/mo (Claude Max 5x, ChatGPT Pro 100) and $200/mo. Metered API
  is ~$2/$10 per million tokens (Sonnet class) and ~$4/$20 (Opus / GPT-5 class),
  so a $20/month metered budget is roughly 1.7M in + 1.7M out on Sonnet.

## Can this be done by 27 May? Straight answer: **not from $0.40.**

The arithmetic above is not a stretch goal, it is a different activity. Funding
rung 5 from a $0.40 wallet needs **+135.8% compounded every month for seven and
a half months with no losing month**. The $20 first rung alone needs +69.8%/month.

The repo's own evidence says the edge to do that does not exist yet, and the
missing edge is not a matter of effort:

- **0 of 40 cells** meet the evidence bar; best out-of-sample win rate ~55%
  (`docs/PRE_LIVE_REQUIREMENTS_2026_10_13.md` §1.5, §3.4).
- The largest out-of-sample sample in the corpus, Donchian Breakout on DOGEUSD
  (n=66), has **expectancy −0.26R**; every strategy loses about **6.2R per
  trade** to an average fee toll of **6.556R** (§1.2). That is a geometry
  problem, not a tuning one.
- The wallet is smaller than the instrument's risk unit: a max-size XRP stop-out
  costs ~**46% of $0.40** — the docs' own phrase is "a gamble ratio, not a plan".
- Uptime, which is the #1 evidence lever, was not steady (five stale-heartbeat
  relaunches on 10-12; a 5-minute round catch-up loop on 10-13).

## Making it achievable — deposit first, then let the edge pay the increment

The ladder is reachable; the *funding source* is what has to change. Nothing
about a 50× monthly compounding requirement is achievable, but the same $227 is:

| Deposit now | Trading must add | Per month over 7.39 months | Same $227 on 27 May? |
| --- | --- | ---: | --- |
| **$129** | +8%/month | 8.0% | yes |
| $158 | +5%/month | 5.0% | yes |
| $99 | +12%/month | 12.0% | yes |
| $227 | 0% | — | yes |

So the honest shape of the plan is: **deposits buy the rungs; the account's job
is to not lose them and add a measured increment**, and the increment is only
"measured" once some cell clears the bar out of sample — which is exactly what
the critical path in `docs/PRE_LIVE_REQUIREMENTS_2026_10_13.md` is about.

Three consequences, stated plainly:

1. **Rung 1 first, and it is a deposit, not a trade.** At $0.40 no stop and no
   sizing rule is honest; at $20 the arithmetic starts to exist.
2. **The rungs are conditional on evidence, not on the date.** Rung 4 and 5 buy
   agent time; if the edge is still unmeasured, that money buys nothing.
3. **The date stays, the funding source moves.** 27 May is achievable for the
   *priced ladder* (deposit + single-digit monthly growth). It is not achievable
   for "the $0.40 wallet compounds into it".

## What is still wrong with this file

Stated so nobody reads the table as a promise:

- The prices are one-day US listings; the used RAM price in particular could
  not be verified as still available, and none of them include tax or shipping.
- `monthly_pct_required` assumes no withdrawals between rungs. Buying a rung
  *does* take the cash out (see `equity_after_purchase`), so a rung bought early
  lowers the base for the next climb — the ladder's order is therefore
  load-bearing, and reordering it changes the arithmetic.
- +8%/month is an assumption used to size the deposit. It is **not** a measured
  property of this system; today the measured value is negative.
