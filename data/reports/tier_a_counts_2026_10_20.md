# Tier A counts — recorded 2026-10-20 (roadmap Phase 0, Oct-20 task)

Roadmap instruction (`docs/REAL_MONEY_ROADMAP_2026_10_19.md`, Phase 0 table):
*"B2 coverage report; B1 gap closure; record Tier A counts. If A2/A5 have no
data, stop and say so."*

Sources (B2 artifacts, both 2026-10-19):
`data/reports/condition_coverage_1h_2026-10-19.json`,
`data/reports/condition_coverage_1m_2026-10-19.json`.

## Tier A bar counts per symbol

Tier A definitions are §3.1 of the roadmap; the counts below are the
`conditions` rows of each coverage report.

### 1h resolution (development window per B1 start dates)

| Symbol | A1 TRENDING_BULL | A2 TRENDING_BEAR | A3 RANGING_LOW_VOL | A4 RANGING_HIGH_VOL | A5 VOLATILE | A6 TRANSITION | bars | coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BTCUSD | 10,095 | 9,568 | 2,144 | 327 | **1,615** | 0 | 23,749 | 99.82% |
| ETHUSD | 9,798 | 9,856 | 2,177 | 1,643 | 0 | 0 | 23,474 | 99.16% |
| XRPUSD | 5,672 | 7,316 | 1,630 | 1,116 | 0 | 0 | 15,734 | 99.82% |
| DOGEUSD | 5,495 | 7,523 | 1,579 | 1,137 | 0 | 0 | 15,734 | 99.82% |
| SOLUSD | 6,200 | 6,893 | 1,576 | 1,065 | 0 | 0 | 15,734 | 99.82% |

Top-1% ATR shock overlay (A5's second half): BTC 239 · ETH 236 · XRP/DOGE/SOL
159 each — all below the 500-bar bar, so the shock half of A5 is UNTESTED
everywhere at 1h except combined with BTC's VOLATILE rows.

### 1m resolution (last-120-day window, 2026-09-07/08 → 2026-10-19)

| Symbol | A1 | A2 | A3 | A4 | A5 VOLATILE | A6 TRANSITION | bars | coverage | shock (top-1%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BTCUSD | 24,482 | 23,518 | 5,833 | 6,057 | 0 | 0 | 59,890 | 99.14% | 600 ✅ |
| ETHUSD | 24,225 | 23,187 | 6,923 | 5,592 | 0 | 0 | 59,927 | 99.19% | 601 ✅ |
| XRPUSD | 23,130 | 22,448 | 7,799 | 6,550 | 0 | 0 | 59,927 | 99.88% | 601 ✅ |
| DOGEUSD | 23,184 | 22,880 | 7,198 | 6,552 | 0 | 0 | 59,814 | 99.69% | 600 ✅ |
| SOLUSD | 23,322 | 22,527 | 7,848 | 6,230 | 0 | 0 | 59,927 | 99.79% | 601 ✅ |

At 1m the shock overlay clears 500 bars on every symbol (600–601 of a
theoretical 1% of ~60k), so A5's shock half IS measured at 1m even though
the `regime()==VOLATILE` half is not.

## The stop-and-say-so finding (roadmap Oct-20 instruction)

**A2 (TRENDING_BEAR): has data.** 6,893–9,856 1h bars per symbol and
22,448–23,518 1m bars per symbol — far above the 500-bar bar. The B1 backfill
achieved its purpose here: the 1m window alone (2026-09→10) is bull/flat, but
the 1h corpus reaches the 2024–2026 bear segments.

**A5 (VOLATILE/shock): split verdict — say so explicitly.**
- `regime()==VOLATILE` rows: **BTCUSD only, 1h only** (1,615 bars, tested).
  All other (symbol, resolution) pairs have **0 VOLATILE bars**.
- shock overlay (top-1% 1h ATR move): UNTESTED at 1h everywhere (159–239
  bars); **tested at 1m on all five symbols** (600–601 bars).
- So A5 is measurable only through the shock half at 1m and the VOLATILE
  half on BTC 1h. A cell that trades the 1m window can be tested in A5 via
  shock labels; a 1h-development cell on ETH/XRP/DOGE/SOL must abstain in A5.

**A6 (TRANSITION): no data anywhere.** 0 bars in every symbol at both
resolutions — `ADX 20–25` never occurs as a labelled state in this corpus.
A6 is UNTESTED universally and the B4 gate abstains there by construction.

## Effect on the abstention policy

`data/reports/condition_abstention_policy.json` (generated 2026-10-20 06:32Z)
merges the two coverage reports with **later-file-wins** semantics, so the 1m
report overwrites the 1h rows for the same symbol. Consequence: the policy
records **A5 UNTESTED for BTCUSD too**, although 1h data measures it
(1,615 bars) — the policy is therefore *more* abstentionist than the raw data
requires. This is the safe direction (abstain where evidence exists but was
overwritten), but it is a merge-semantics artifact, not a measurement: the
builder (`tools/build_abstention_policy.py`) takes the newest report per
symbol rather than unioning bars across resolutions. Recorded here as a known
limitation; a cross-resolution union would need a policy regeneration and is
queued behind the baseline matrix run.

## Consequences for Phase 1

1. Cells developed on the **1m window** can be measured in A1–A4 + A5(shock);
   A6 must abstain.
2. Cells developed on the **1h corpus** can be measured in A1–A4; A5 only on
   BTCUSD; A6 must abstain.
3. §4.2 line 1 requires "n ≥ 30 in each Tier A condition that is not marked
   UNTESTED" — with A6 universally UNTESTED, it does not gate; A5 gates only
   where tested (BTC 1h, or 1m-shock).
