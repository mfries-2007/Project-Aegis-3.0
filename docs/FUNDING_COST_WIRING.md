# Funding Cost — Wiring, Contracts, and How To Enable It

**Status: WIRED (2026-10-05, commit `5a050ad`). The backtest engine
subtracts funding inside `pnl`; the live journal path reports it beside
`pnl` without rewriting it. Rates are MEASURED and cached on this tree.
Funding is still not PRICED where the settlement interval is unset, and
those rows take the `None` branch — `funding_paid=None`, a reason
saying the figure EXCLUDES funding, and `pnl_after_funding=None`. That
is the designed behaviour, not a gap: an unpriceable cost must never be
rendered as a measured zero.**

The two paths differ on purpose. A backtest is forward-looking, so an
optimistic `pnl` is what the run exists to disprove and funding belongs
inside it. A journal row is history, and rewriting recorded PnL the day
a cost got wired would make every already-written number irreproducible
from its inputs.

Date: 2026-10-04 (section 6 updated same day after a successful refresh;
status updated 2026-10-05 when the wiring landed)

---

## 1. Why this existed and what was wrong

Two trading costs were tracked. One was not.

| Cost | Modelled | Measured | In PnL |
|---|---|---|---|
| Fees | yes (`config/instruments.py`) | yes (`execution/realised_fees.py`, from `/v2/fills`) | yes |
| **Funding** | yes (since 2026-10-05) | yes (`config/funding_rates.py` cache) | **yes — engine subtracts, journal reports** |

Until 2026-10-05, `execution/funding.py` had correct, well-tested
arithmetic and was imported by **nothing but its own test**, so it was
in no PnL the engine produced — and therefore in no export, no
R-multiple, and no validation scorecard built from them. That is the
history this document was written to explain; the wiring it describes
landed in `5a050ad` and is pinned by `tests/test_funding_wiring.py`.

That omission is material rather than pedantic. `docs/REMAINING_WORK`
records a 3–6h average hold, and Delta settles funding every 8h, so a
swing routinely crosses a settlement boundary and pays it. At the
measured rates (below) the cost is small per trade but systematic, and
systematic is exactly what a validation corpus must not be blind to.

## 2. The three rules this wiring enforces

### Rule 1 — the sign is not a toll

Funding is a **transfer between longs and shorts**, and which side pays
depends on the sign of the rate:

- rate > 0 → **longs pay**, shorts receive
- rate < 0 → **shorts pay**, longs receive

So `funding_paid` is **signed**: positive always means *this trade paid*,
negative always means *this trade received*, for both sides. An engine
that subtracted `abs(funding)` would produce numbers the right size and
the wrong money, and no magnitude assertion would catch it.

### Rule 2 — unmeasured is not zero

`None` means *we have not measured this*. `0.0` means *measured, and it
is free*. These are different claims about money and must never be
conflated.

This is not hypothetical: `/v2/products` also lists spot pairs whose
`annualized_funding` is literally `0.0`, and those have no funding at
all. `fetch_annualized_funding` deliberately drops them. A spot-derived
`0.0` sailing through would turn every unknown into a confident "this
trade cost nothing".

A measured `0.0` is still a real fact — it means the hold crossed **no**
settlement. That is why it is a float and not `None`.

### Rule 3 — the interval is never assumed

Delta's contract page says settlement is "broadly every 8 hours" but
that "exact intervals may vary depending on the product, such as 1
hour, 2 hours, or 4 hours". The interval scales the cost **linearly**,
so a wrong one is not a rounding error.

`interval_hours` is therefore **required**, never defaulted. A rate with
no interval is unpriceable, and a missing timestamp is unpriceable —
because hold length is what decides how many settlements are charged.
A missing `opened_at` must never render as zero crossings: a 1-minute
hold and an unknown hold would then look identical, and they mean
opposite things.

## 3. Where the rate comes from

`config/funding_rates.py` — a cached snapshot, not a constant:

```bash
python -X utf8 -m config.funding_rates             # print what is cached
python -X utf8 -m config.funding_rates --refresh   # fetch and write
```

Written to `data/execution/funding_rates.json`:

```json
{"fetched_at": "...", "rates": {"BTCUSD": {"annualized_pct": 10.95, "interval_hours": null}}}
```

`--refresh` **raises rather than writing** if the fetch comes back
empty, because an empty file reads as "measured, and free".

### Why this file lives in `config/` and not `execution/`

`tests/test_execution_safety.py::test_execution_layer_is_disconnected_from_trade_paths`
forbids `backtesting/` (and `strategy/`, `decision/`, `learning/`,
`app/`, `paper_trading/`) from importing the `execution` package at all.
A backtest has to price funding; the arithmetic lives in
`execution/funding.py`; therefore the file that lets the rest of the
tree reach it has to sit **outside** `execution/`. `config/` is the
right home for the same reason `config/instruments.py` holds the
measured fee tier: this is a *measurement with a source*, not a
behaviour.

## 4. The two contracts, and why they differ

There are exactly two consumers and they treat the number differently.
**This asymmetry is deliberate.**

| Consumer | `pnl` | funding |
|---|---|---|
| `backtesting/backtest_engine.py` | **funding subtracted** | `funding_paid` on every trade record |
| `storage/size_math.compute_correction` | **untouched** | `funding_paid` + `pnl_after_funding` added |

**Backtest — subtract.** A backtest is a forward-looking experiment. It
should carry every cost a real trade would carry, or it reports a PnL
no real trade could have produced. Nothing already written changes: new
runs, new numbers.

**Journal — report, never rewrite.** Journal rows are history.
Retroactively folding funding into a stored `pnl` would make every
already-written number a lie and would break reproducibility of the
corpus those numbers built. This is the same additive contract
`execution/realised_fees.py` uses for `fees_realised`: the modelled
`pnl` stays, the measurement sits beside it.

`pnl_after_funding` is `None` — **not** `pnl` — when the cost could not
be priced, because a silently-identical number is indistinguishable
from a funding-free trade.

## 5. Fields on every affected record

Backtest trade records:

```python
"funding_paid":          float | None,   # signed
"funding_reason":        str | None,     # why None, when None
"funding_interval_hours": float | None,
```

Journal / demo-close records add:

```python
"pnl_after_funding":     float | None,
```

## 6. Current state on this tree: rates MEASURED, interval still unset

**Updated 2026-10-04 17:12.** The earlier version of this section said
`--refresh` was blocked on Delta's API-key IP whitelist. That is no
longer true — `/v2/products` is reachable from this machine and the
refresh **succeeded**, writing 213 symbols:

```bash
python -X utf8 -m config.funding_rates --refresh
```

Measured rates for the symbols this system trades:

| Symbol | annualized_funding |
|---|---|
| BTCUSD, ETHUSD, DOGEUSD, XRPUSD | 10.95 %/yr |
| SOLUSD | 32.85 %/yr |
| PAXGUSD | 0.219 %/yr |

**But funding is still not priced, and must not be assumed to be.** The
refresh deliberately writes `interval_hours: null`, because Delta does
not publish a per-product settlement interval we can read. So
`funding_for("BTCUSD")` returns `(10.95, None)` and the cost is
unpriceable:

```
funding_paid   = None
funding_reason = "funding rate measured but settlement interval unknown; ..."
```

This is Rule 3 doing its job: a rate without an interval cannot be
scaled into money, and defaulting it to 8h would silently move every
funding figure by whatever the true schedule happens to be.

So backtest PnL on this tree **still excludes funding**, loudly rather
than silently. To finish enabling it, one decision is needed:

```bash
export AEGIS_FUNDING_INTERVAL_HOURS=8   # or edit interval_hours in the file
```

`AEGIS_FUNDING_INTERVAL_HOURS` is an **override**, never a default. It
is validated against the four intervals Delta documents (1/2/4/8);
an invalid value (e.g. `7`) yields `None` rather than being accepted.
**Which interval to set is the operator's call, not the code's** — that
is the entire reason this is an env var instead of a constant.

Worked example once set: BTC long, 10.95 %/yr, 8h interval, $10,000
notional, 24h hold → 3 crossings → **$3.00 paid**.

The snapshot is gitignored (regenerable, and a committed one would
silently become the rate every backtest in that checkout prices at).

## 7. Verification

`tests/test_funding_wiring.py`. The important property is that it is
**non-vacuous**, which took three attempts:

1. v1 re-implemented the engine's arithmetic *inside the test* — it was
   checking itself against itself. Deleting the subtraction left it
   fully green.
2. v2 drove the real `run()` through a fake analysis that returns
   `side="WAIT"`, so it opened **zero** positions;
   `report["trade_summaries"]` came back empty and every
   `for trade in trades:` body never executed. Also fully green.
   *A loop over an empty list proves nothing.*
3. v3 calls `BacktestEngine._complete_trade` — the exact method that
   computes net PnL and subtracts funding — with a real position dict,
   and asserts against an **independent** closed form
   (`annualized% / 100 / intervals_per_year × crossings × notional`).

Every mutation below was applied and confirmed to turn tests red:

| # | Mutation | Result |
|---|---|---|
| A | engine stops subtracting funding | 3 red |
| B | engine coerces the sign with `abs()` | 2 red |
| C | engine renders unmeasured as `0.0` | 2 red |
| D | journal folds funding into `pnl` | 4 red |
| E | journal coerces unknown to `0.0` | 3 red |
| F | demo recorder stops passing `opened_at` | 1 red |
| G | shared path drops the sign | 3 red |
| H | shared path coerces unknown to `0.0` | 2 red (after adding the test below) |
| I | naive timestamp read as UTC | 1 red |

Mutation **H survived** its first attempt. Every *other* route to
`paid=None` inside `funding_cost` is short-circuited upstream (no rate,
no interval, no hold span), so the only remaining route — an
unrecognised side — had no test. That is the kind of hole a green suite
hides, and it is why the mutation is listed rather than just the fix.
