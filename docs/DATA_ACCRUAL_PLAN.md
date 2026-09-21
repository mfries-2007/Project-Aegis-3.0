# Data Accrual Plan — labeled learning rows

Generated 2026-09-21 from the measured accrual rate (phase 14
"Model Health" panel computes this live on every refresh).

## Where we stand

| Quantity | Value (measured 2026-09-21) |
|---|---|
| Labeled learning rows | 41 |
| Accrual rate | **9.1 rows/week** (41 rows over 31.7 days) |
| Ships eligible now | 0 (trainer keeps the model: OOS AUC 0.286 < 0.55) |
| Evidence cells with n≥30 | 1 (not dampening — expectancy positive) |

## Gates on the path, in the order they bind

1. **n=30 per cell / ship gate** (MIN_CELL_TRADES, MIN_SHIPPED_ROWS):
   the first bar. At 9.1/week a single active strategy|regime cell
   fills in ~3.3 weeks **of its own trades** — but the accrual is
   spread across cells, so the binding constraint is per-cell
   concentration, not the total.
2. **Trainer ship gate** (OOS AUC > 0.55 AND positive EV subset AND
   n≥30 at cutoff AND beats the shuffled-label null by 2σ): needs
   hundreds of rows to have any chance; the null-model gate alone
   demands enough data to separate signal from shuffle noise.
3. **Evidence-table validation** (50 per cell, WR ≥ 80%): the
   research-trust bar; months away at current rates.
4. **Statistical validation** (Wilson bounds, OOS stability): applies
   after the above; not the bottleneck.

## Projections at the measured rate (unleveraged)

| Target | Weeks | ETA |
|---|---|---|
| 100 rows | ~7 | ~2026-11-06 |
| 300 rows | ~29 | ~2027-04-09 |
| 1000 rows | ~106 | ~2028-10-01 |

## The honest conclusion

At 9.1 rows/week the ML model does not earn shipping weight on any
plausible horizon — **the bottleneck is row production, not model
quality**. The levers, in impact order:

1. **Demo automation uptime** — every automated demo close is one
   labeled row. The demo loop is the only source of REAL labeled rows
   (backtest rows are not decision-context rows). Uptime hours map
   ~linearly to rows.
2. **Verify the legacy SQLite population (checked 2026-09-21):**
   `ingest_all()` reports 41/41 already ingested — the JSONL learning
   sources are fully covered. The SQLite `trades` table holds ~92
   further rows that are NOT wired into the learning pipeline; if any
   carry decision context they are a one-time backlog worth ~10 weeks
   at current rates. Worth a dedicated migration pass before assuming
   the 9.1/week rate is the ceiling.
3. **More symbols per hour** (when supported): doubles rows without
   doubling calendar time.
4. **Do NOT**: relax ship gates, lower MIN_SHIPPED_ROWS, or train on
   backtest rows to "fill the store" — that manufactures exactly the
   small-sample lies the whole pipeline exists to prevent.

## Review triggers

- Re-measure after the next round (row count, per-cell concentration).
- If the ingestion fix lands, regenerate this table — all ETAs halve.
