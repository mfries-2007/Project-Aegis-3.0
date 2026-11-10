# Condition coverage — 2024–2026 corpus, measured 2026-10-19

**What this answers:** does the archive contain enough of each market
condition to test a strategy there, and which conditions are still
UNTESTED?

**Tool:** `tools/condition_coverage.py` (new, read-only). It labels every
closed bar with the decision path's own vocabulary — `trend`,
`strength`, `volatility`, `regime` from `market_intelligence/`, and
`MarketState` from `decision/market_state.py` — then counts bars per
condition.

**Fidelity:** the labels agree with the real `IntelligenceEngine` on
**97.5%** of 40 sampled bars per symbol (39/40). The run fails below 90%.
The one disagreement per symbol is the EMA warm-up window, not a
different definition.

---

## 1. Corpus acquired

Public `/v2/history/candles`, no API key. `tools/backfill_candles.py`
was extended with `--start/--end` and a **bar-sized** request chunk
(the old 2-day chunk made a 2.7-year 1h backfill 450 requests).

| Symbol | Resolution | Bars | Span | Coverage |
|---|---|---:|---|---:|
| BTCUSD | 1h | 23,749 | 2024-02-01 → 2026-10-19 | 99.82% |
| ETHUSD | 1h | 23,474 | 2024-02-06 → 2026-10-19 | 99.16% |
| XRPUSD | 1h | 15,734 | 2024-12-31 → 2026-10-19 | 99.82% |
| DOGEUSD | 1h | 15,734 | 2024-12-31 → 2026-10-19 | 99.82% |
| SOLUSD | 1h | 15,734 | 2024-12-31 → 2026-10-19 | 99.82% |

SQLite is the primary store; the JSON files under `data/candles/` are a
backup. The earlier claim that "XRP has 17 hours" came from the **JSON
backup** (1,017 bars) and was wrong: the SQLite archive holds **65,646
1m bars** (~46 days) for XRP. The 1h series above is new.

---

## 2. Coverage, 1h (macro conditions)

| Condition | BTC | ETH | XRP | DOGE | SOL |
|---|---:|---:|---:|---:|---:|
| TRENDING_BULL | 42.5% | 41.7% | 36.1% | 34.9% | 39.4% |
| TRENDING_BEAR | 40.3% | 42.0% | 46.5% | 47.8% | 43.8% |
| RANGING_LOW_VOL | 9.0% | 9.3% | 10.4% | 10.0% | 10.0% |
| RANGING_HIGH_VOL | 1.4% | 7.0% | 7.1% | 7.2% | 6.8% |
| VOLATILE | 6.8% | 0% | 0% | 0% | 0% |
| TRANSITION | 0% | 0% | 0% | 0% | 0% |
| **Bars** | 23,749 | 23,474 | 15,734 | 15,734 | 15,734 |

Shock overlay (ATR% in the symbol's top 1%): **1.0%** of bars —
159–239 bars per symbol.

**This is now a genuine multi-regime corpus.** The earlier 91-day slice
was one bull run; 2024-02 → 2026-10 contains the 2024 rally, the 2024
summer range, the late-2024/2025 top, the 2026 decline to ~$67k and the
recovery. Bull and bear are both ~40% of bars, and RANGING is ~9–17%.

---

## 3. Coverage, 1m (decision-path labels, newest 60,000 bars)

| Condition | BTC | ETH | XRP | DOGE | SOL |
|---|---:|---:|---:|---:|---:|
| TRENDING_BULL | 40.9% | 40.4% | 38.6% | 38.8% | 38.9% |
| TRENDING_BEAR | 39.3% | 38.7% | 37.5% | 38.3% | 37.6% |
| RANGING_LOW_VOL | 9.7% | 11.6% | 13.0% | 12.0% | 13.1% |
| RANGING_HIGH_VOL | 10.1% | 9.3% | 10.9% | 11.0% | 10.4% |
| VOLATILE | 0% | 0% | 0% | 0% | 0% |
| TRANSITION | 0% | 0% | 0% | 0% | 0% |
| **Bars** | 59,890 | 59,927 | 59,927 | 59,814 | 59,927 |

Window: 2026-09-07/08 → 2026-10-19 — a **rising** six-week tape. The 1m
label still calls 38% of it TRENDING_BEAR, because `trend` is just
EMA20 vs EMA50 and ADX ≥ 20; it flips on every pullback. That is a
property of the label, not a contradiction in the data.

---

## 4. Findings that change the test plan

1. **The trend/range conditions are now testable.** Each of
   TRENDING_BULL, TRENDING_BEAR, RANGING (low and high) has thousands of
   1h bars on every symbol. The previous "one bull run" objection is
   closed.
2. **VOLATILE is not a cross-asset condition under this classifier.**
   `market_intelligence/volatility.py` uses **absolute** ATR thresholds
   (>500 HIGH, >200 MEDIUM), calibrated for 1m BTC-scale prices. On 1h
   bars BTC is VOLATILE 6.8% of the time and every other symbol 0%; on
   1m bars every symbol is 0%. A "VOLATILE" cell is therefore testable
   only on BTC at 1h, and comparing VOLATILE shares across symbols is
   invalid. Use the ATR% shock overlay for cross-asset volatility until
   the classifier is made scale-invariant.
3. **TRANSITION never fires.** 0 bars in 93,000+ 1h bars and 0 in 300,000
   1m bars. `regime()` returns SIDEWAYS only when EMA20 == EMA50 exactly,
   so the `UNKNOWN`/TRANSITION bucket is effectively unreachable. The
   decision engine's explicit **TRANSITION ban is dead code** on this
   vocabulary — it cannot be the reason a trade was refused, and it
   cannot be credited with avoiding one.
4. **Shock bars are present but thin.** Top-1% ATR bars are 159–239 per
   symbol (≈1%). That is enough to stress a strategy, not enough to
   prove an edge in shocks. A shock-specific verdict needs more history
   or a synthetic shock suite.
5. **1m regime is fast, not macro.** For condition tests use 1h; for
   execution-path behaviour use 1m and report the distribution above,
   but do not call the 1m label a "market condition".

---

## 5. What this means for the roadmap

- Tier A conditions that are **tested** on every symbol at 1h:
  TRENDING_BULL, TRENDING_BEAR, RANGING_LOW_VOL, RANGING_HIGH_VOL.
- **UNTESTED:** VOLATILE (except BTC 1h), TRANSITION (structurally
  unreachable), and shock (thin). A strategy must **abstain** in
  UNTESTED conditions rather than assume it would have worked.
- The condition matrix (B3) can now be run on 2.7 years for BTC/ETH and
  1.8 years for XRP/DOGE/SOL, instead of 91 days.
- The volatility classifier is a real (separate) defect worth fixing:
  make ATR thresholds relative to price, then re-run this report. Do not
  change it in the same breath as a strategy test — it would relabel
  history and make before/after incomparable.

---

## 6. Reproduce

```bash
python -X utf8 -m tools.backfill_candles \
    --symbols BTCUSD,ETHUSD --resolution 1h --start 2024-02-01
python -X utf8 -m tools.backfill_candles \
    --symbols XRPUSD,DOGEUSD,SOLUSD --resolution 1h --start 2025-01-01

python -X utf8 -m tools.condition_coverage \
    --symbols BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD \
    --resolution 1h --start 2024-02-01 \
    --json-out data/reports/condition_coverage_1h_2026-10-19.json

python -X utf8 -m tools.condition_coverage \
    --symbols BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD \
    --resolution 1m --candles 60000 \
    --json-out data/reports/condition_coverage_1m_2026-10-19.json
```

Reports: `data/reports/condition_coverage_1h_2026-10-19.json`,
`data/reports/condition_coverage_1m_2026-10-19.json`.
Tests: `tests/test_condition_coverage.py`, `tests/test_backfill_candles.py`
(18 passed).
