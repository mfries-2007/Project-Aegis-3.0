# P0.2 adjudication sheet — the 5 phantom/unit-mismatched store clusters

**Date:** 2026-10-18 · **Status:** ✅ DECIDED AND APPLIED 2026-10-18 — operator approved "Apply recommended"; `tools/adjudicate_p0_clusters.py` archived ids 106, 107, 108, 110 (backup `data/aegis.db.pre_p0_adjudication`, report `data/trades/p0_adjudication_report.json`); reconcile re-run ambiguous 5 → 3 (the 3 are adjudicated keeps: 58/59, 105/114, 112/113)
**Source:** `python -X utf8 -m tools.reconcile_trades_db` (exit 0, 2026-10-18) →
`data/trades/reconciliation_report.json`

## Where P0.2 stood before today

- The forward path has been sound since 2026-10-07: every row written since
  then carries `opened_at`. The defect is historical only.
- Every row in the 5 clusters below has `opened_at IS NULL` **and** no
  `signal_id` column exists in the store schema — so the documented identity
  rule (`opened_at` / `signal_id`) has **nothing to test**. That is why no
  automatic rule may decide these, and why the rule *do not key on prices*
  stands: ids 130/131 share entry, exit, quantity AND pnl with `opened_at`
  8 s apart and are **two real trades**.

## What changed today (2026-10-18)

The reconciler's own sanctioned rules fired on rows that ARE decidable
(auto-action, report written, exit 0):

| Action | Count | What |
|---|---:|---|
| archived | 14 | `result/exit both NULL` phantom twins from the old INSERT-only close bug (+1 re-close of id 135) |
| deduped | 1 | same-position re-close |
| store before → after | 91 → 76 | closed rows; 76 remain, of which **5 clusters (12 rows) await this sheet** |
| ledger dedupe (P0.1) | 0 removed | `tools/dedupe_trade_ledger` clean, 49 rows, exit 0 |

Nothing in the 5 clusters was touched — per the standing rule they are
**reported for a human, never deleted by a tool**.

## The 5 clusters, with non-price evidence

Evidence columns are insertion `timestamp` (the store's own write time),
decision parameters, and account-feasibility — **not price agreement**, which
the rule forbids as an identity key.

### Cluster 1 — ETHUSD ids 58, 59 — AMBIGUOUS, operator call
| id | written (timestamp) | qty | leverage | pnl | result |
|---|---|---:|---:|---:|---|
| 58 | 2026-08-19 21:51:33 | 0.01 | 1 | +0.696 | WIN |
| 59 | 2026-08-19 21:51:47 | 0.01 | 1 | +0.696 | WIN |

Identical on every field, written **14 s apart**, pre-2026-10-07 era
(strategy/source null). Same shape as the real ids 130/131 pair, so proximity
+ identical economics **cannot prove** duplication. **Recommendation: keep
both** (excluding them from performance evidence costs nothing; deleting a
real trade costs a real loss) — or quarantine 59 as a re-record if the
operator accepts the 14 s gap as one write burst.

### Cluster 2 — BTCUSD ids 105, 106, 107, 114 — PARTIALLY DECIDED
| id | written | qty | strategy | reason | pnl |
|---|---|---:|---|---|---:|
| 105 | 2026-10-03 20:38:31 | 0.005 | `T` | DEMO FILL | +0.1457 |
| 106 | 2026-10-03 20:50:35 | 0.005 | `T` | DEMO FILL | +0.1457 |
| 107 | 2026-10-03 20:51:30 | 0.005 | `T` | DEMO FILL | +0.1457 |
| 114 | 2026-10-04 17:32:45 | **0.001** | **Trend Following** | DEMO FILL | +0.0291 |

- **105/106/107**: same trade written three times (identical qty, strategy
  string and economics; second and third writes 13 min and 55 s after the
  first). **Recommendation: keep 105 (first close — the same first-close
  rule the sanctioned dedupe tools use); quarantine 106, 107.**
- **114 is NOT a duplicate** — different quantity, different strategy string,
  written the next day. It only shares entry/exit prices with the others, and
  price agreement is explicitly not identity. **Keep 114 unconditionally.**

### Cluster 3 — XRPUSD ids 108, 109 — UNIT MISMATCH, decidable by feasibility
| id | written | qty | leverage | fees | pnl |
|---|---|---:|---:|---:|---:|
| 108 | 2026-10-04 12:20:42 | **36,978** | 15 | 65.76 | **+731.04** |
| 109 | 2026-10-04 12:21:15 | 298 | 40 | 0.53 | +5.89 |

Same decision written twice **33 s apart** (identical entry/stop/TP,
R-multiple 2.7524, regime, `TAKE PROFIT`). One row books **36,978 XRP /
+731.04 / fees 65.76** on an account the checklist measures as **sub-$5** —
the checklist itself names this exact row as phantom evidence
(`REAL_MONEY_READINESS_CHECKLIST.md` row 0.2: "+731.04 (XRPUSD) on a
sub-$5 account, the same trades also booked at … +5.89").
**Recommendation: keep 109 (the feasible booking); archive 108 as the
unit-corrupted twin.**

### Cluster 4 — SOLUSD ids 110, 111 — UNIT MISMATCH, decidable by feasibility
| id | written | qty | leverage | fees | pnl |
|---|---|---:|---:|---:|---:|
| 110 | 2026-10-04 12:40:43 | **459** | 15 | **65.44** | **−332.30** |
| 111 | 2026-10-04 12:43:26 | 3 | 40 | 0.43 | −2.17 |

Same decision written twice **2.7 min apart** (identical levels, R −1.2452,
`STOP LOSS`). **−332.30 with 65.44 fees is impossible on a sub-$5 account**
(the same infeasibility class the checklist already used for BTCUSD −248.87).
**Recommendation: keep 111 (feasible booking); archive 110.**

### Cluster 5 — XRPUSD ids 112, 113 — AMBIGUOUS, operator call
| id | written | qty | leverage | pnl |
|---|---|---:|---:|---:|
| 112 | 2026-10-04 15:16:18 | 321 | 40 | +6.37 |
| 113 | 2026-10-04 15:17:51 | 291 | 40 | +5.78 |

Written **93 s apart** with the same decision levels but *different*
quantities (321 vs 291) — neither size is infeasible and the quantities do
not match, so this is neither a pure re-record nor a pure unit bug. No
identity exists. **Recommendation: keep both** (excluded from performance
evidence until the operator says otherwise).

## Decision summary for §J

| Cluster | Recommendation | Action if approved |
|---|---|---|
| 1 ETH 58/59 | keep both | none |
| 2 BTC 105/106/107/114 | keep 105 + 114 | archive 106, 107 |
| 3 XRP 108/109 | keep 109 | archive 108 |
| 4 SOL 110/111 | keep 111 | archive 110 |
| 5 XRP 112/113 | keep both | none |

Archiving = move to `data/trades/archived_phantom_trades.jsonl` with reason
(provenance preserved; nothing destroyed), same shape as the reconciler's own
archivals. The 4 rows recommended for archive (106, 107, 108, 110) carry
**+211.70 of phantom PnL** (+0.146×2 + 731.04 − 332.30) that currently sits
in the performance evidence.

Until decided: **all 12 rows stay excluded from performance evidence**
(documented rule, P0_RECONCILIATION_2026_10_15.md §4).
