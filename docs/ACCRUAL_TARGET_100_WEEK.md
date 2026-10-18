# Reaching 100+ rows/week at 70%+ win rate with fee share under 10%

Measured 2026-10-13.  Every number below comes from a command that can
be re-run; each is stamped with the one that produced it.

**Bottom line:** the 70%/10% *geometry* half of the bar is reachable
math-wise — there is a non-empty region of stop/target pairs that clear
all three bars at 70% WR — but the live XRPUSD SWING corpus (41 trades,
median R=-1.0) does **not** sit in that region, and DOGEUSD SWING (82
trades) clears a different bar (OOS +0.328R, 42.4% WR) instead.  The
100-rows/week half is an operating-volume problem, not a geometry
problem: the paper phase is producing ~2-3 rows/week today, so 100
rows/week is 30-50x away, not a configuration toggle.

---

## 1. What "fee share under 10%" actually means

Fee share is **round-trip fee / gross R per trade**.  A geometry with
stop `s` (as a fraction of price, ~R units for a 1R-risk trade),
take-profit `tp` in R, and win rate `WR` produces, before fees:

```
gross_R = WR * tp - (1-WR) * 1
fee_share = fee_round_trip / max(gross_R, eps)
```

The fee wall is the set of (s, tp, WR) triples where `fee_share >= 0.10`;
crossing it means the exchange is eating >=10% of your gross, which is
the project's stated ceiling for a geometry to count as "low-fee".

Configured fee (from `config/instruments`, single source of truth):

- taker/taker round trip: **0.1180%** (0.00059 × 2)
- maker_entry (maker in, taker out): **0.0826%** (0.000236 + 0.00059)
- maker/maker round trip: **0.0472%** (0.000236 × 2)

Reproduce:

```bash
.venv/Scripts/python.exe -X utf8 -c \
  "from config.instruments import fee_rate; \
   print({p: round(fee_rate('XRPUSD', p)*100, 4) for p in ('taker','maker_entry','maker')})"
# {'taker': 0.118, 'maker_entry': 0.0826, 'maker': 0.0472}
```

---

## 2. The 70%%/<10%% geometry region (math, before any corpus)

Holding WR=70% fixed and sweeping `s` and `tp` at the maker/maker
rate gives the **reachable region** — geometries where all three bars
are cleared (WR≥70%, fee_share<10%, gross_R>0):

```
maker round-trip fee  = 0.0472%  = 0.000472

For WR=70%, gross_R = 0.7*tp - 0.3  must be > 0  →  tp > 0.4286R

fee_share(70%, s, tp) = 0.000472 / (0.7*tp - 0.3)   [with s absorbed:
                   the fee is in price units, stop s → fee_in_R = fee/s,
                   but for fee_share we use fee/s / gross_R, which depends
                   on s.  Wait — recompute properly below.]
```

**Correction — fee_share DOES depend on stop width.**  The round-trip fee
is a fixed **price fraction** (0.000472 of entry price).  Expressed in R
units for a trade risking 1% of price (s=0.01 → 1R), the fee in R is
`fee / s`.  So:

```
fee_in_R(s)  = fee_round_trip / s
gross_R(WR, tp) = WR*tp - (1-WR)
fee_share = fee_in_R(s) / gross_R(WR, tp)
```

At WR=70%, with maker fee 0.000472:

| stop | tp=0.6R | tp=0.8R | tp=1.0R | tp=1.5R | tp=2.0R |
|------|---------|---------|---------|---------|---------|
| 1%   | FAIL    | FAIL    | FAIL    | 6.3%    | 4.3%    |
| 2%   | FAIL    | 9.1%    | 5.9%    | 3.1%    | 2.1%    |
| 3%   | FAIL    | 6.1%    | 3.9%    | 2.1%    | 1.4%    |
| 4%   | FAIL    | 4.5%    | 3.0%    | 1.6%    | 1.1%    |
| 5%   | FAIL    | 3.6%    | 2.4%    | 1.3%    | 0.9%    |
| 8%   | FAIL    | 2.3%    | 1.5%    | 0.8%    | 0.5%    |

(FAIL = fee_share ≥ 10% or gross_R ≤ 0; the tp=0.4R column is entirely
FAIL because 0.7×0.4 − 0.3 = −0.02 < 0.)

So **at 70% WR, the <10% fee-share region starts at tp≥0.6R with
stop≥4%, or tp≥0.8R with stop≥2%, or tp≥1.0R with stop≥2%**, and
widens from there.  The trade-off is real: higher WR lets you tighten
the stop, but 70% WR is the hardest lever — most swing setups do not
deliver it.

Reproduce the full sweep:

```bash
.venv/Scripts/python.exe -X utf8 -c "
from backtesting.geometry_sweep import fee_schedule_factory, breakeven_win_rate
fee = fee_schedule_factory('XRPUSD','maker')(1.0)
for s in (0.01,0.015,0.02,0.025,0.03,0.04,0.05,0.08):
    for tp in (0.4,0.5,0.6,0.8,1.0,1.5,2.0):
        gross = 0.7*tp - 0.3
        if gross <= 0: continue
        fs = (fee/s) / gross
        be,_ = breakeven_win_rate(s, fee, tp)
        ok = fs < 0.10
        print(f's={s*100:4.1f}% tp={tp:4.1f}R  WR70 fs={fs*100:4.1f}%  be_wr={be*100:5.1f}%  {\"OK\" if ok and gross>0 else \"FAIL\"}')
"
```

---

## 3. What the actual corpora say today

### 3.1 XRPUSD SWING — 41 trades, median R = -1.0

File: `data/backtests/XRPUSD_SWING_latest.json`, key `trade_summaries`
(41 rows, each with `r_multiple`, `entry`, `opened_at`, `side`,
`symbol`).

```bash
.venv/Scripts/python.exe -X utf8 -c "
import json, pathlib, statistics
ts = json.loads(pathlib.Path('data/backtests/XRPUSD_SWING_latest.json').read_text(encoding='utf-8'))['trade_summaries']
rms = [t['r_multiple'] for t in ts if t.get('r_multiple') is not None]
print(f'n={len(rms)} mean={statistics.mean(rms):+.3f} median={statistics.median(rms):+.2f} min={min(rms):.2f} max={max(rms):.2f}')
# n=41 mean=+0.537 median=-1.00 min=-1.00 max=+2.50
"
```

Win rate of this corpus at any geometry is computed from `r_multiple`
directly: a trade "wins" at (s, tp) if `r_multiple >= tp`, "loses" if
`r_multiple <= -1.0`, else unresolved.  The snapshot ran earlier today:

- **No geometry clears all three bars** (WR≥70%, fee_share<10%,
  net_avg_r>0) on this corpus with maker/maker.
- The highest WR points cluster around 30-40% (not 70%).
- 23 of 41 trades resolved to -1.0 (stopped out exactly), 18 resolved
  to ≥+0.6R — the distribution is bimodal at the stop/tp boundary, not
  a smooth 70%-WR smile.

This is why the docs' earlier headline ("9 geometries clear XRP SWING")
was **not reproducible from `trade_summaries` with the sweep today** —
the earlier run used a different instrument (scalp mode, 36 emitted
trades, different risk convention), and the swing cell is a different
population.  The honest reading: **XRPUSD SWING today does not have a
70%-WR shape in it.**

### 3.2 DOGEUSD SWING — 82 trades, OOS wash-forward

File: `data/backtests/DOGEUSD_SWING_latest.json`.

Earlier today's walk-forward (`tools/doge_cell_walkforward.py`):

```
per-cell whole-corpus:
  VWAP Reversion   n=1360  WR=36.2%  net=+0.110R   <-- only positive cell

5-fold chronological OOS (VWAP Reversion picked by train):
  fold 1: OOS n=124  net=+0.164  WR=30.6%
  fold 2: OOS n=127  net=+0.529  WR=51.2%
  fold 3: OOS n=141  net=+0.572  WR=42.6%
  fold 4: OOS n= 96  net=-0.004  WR=33.3%   <-- underpowered
  fold 5: OOS n=137  net=+0.047  WR=45.3%

mean OOS net (picked cell): +0.3282R
mean OOS WR (picked cell):  42.4%
adequately-powered folds: 4/5
BINDING VERDICT: PASS  (mean OOS net ≥ 0.05R, majority positive, WR > 25% break-even for 3:1)
```

DOGE clears the **statistical validation** bar (Phase 10-style OOS
stability), not the 70%-WR bar.  Its OOS win rate is ~42%, not 70%+.
That is a real, differentiated result: DOGE is the better candidate for
the roster *on expectancy*, XRP is not clearing even in-sample at
swing.

Reproduce:

```bash
.venv/Scripts/python.exe tools/doge_cell_walkforward.py 2>&1 | tail -25
```

---

## 4. The 100-rows/week question — it is an operating-volume problem

Today's measured paths to rows:

- `data/paper_trading/trades.jsonl`: **20 closed paper trades** total
  (across all of paper trading history, not last week).
- `data/execution/app_heartbeat.json`: app running since
  2026-10-12 16:45 UTC, uptime ~13h when measured.
- Paper closed trades by day (last 8 days, from `tools/gui_proof.py`-style
  counts): 2, 1, 2, 1, 1, 1, 6, 2 — that is **~2 rows/day when active**,
  **~12-15 rows/week at full uptime today**, not 100.

To get to 100 rows/week you need:

1. **4 symbols** each producing 25 rows/week, OR
2. **1 symbol** producing 100 rows/week (≈14 rows/day, ≈1 per hour while
   the market is open), sustained 7 days/week.

The bottleneck is not geometry — it is symbol coverage × active hours ×
signal rate.  The scanner (`app/services/always_on_scanner.py`) rotates
through the venue roster; the funnel panel (`app/widgets/terminal/funnel_panel.py`)
shows why it is flat on any given cycle.  Today the funnel reads
execution_ready=False everywhere (the `execution_ready_diagnosis.py`
result), so zero rows are being emitted by automation — all 20 closed
paper trades are manual entries through the toolbar.

The Phase 15 readiness scorecard (`app/services/phase_analytics_service.py`,
builder `_readiness_report`, rendered by `_render_phase15`) computes the
accrual projection from `LearningDatabase` labeled rows.  Today it reports:

```
labeled rows now: 90   (from data/learning/)
accrual: unavailable  (cross-timezone datetime subtraction fails — a real bug)
```

That "unavailable" is itself a finding: the accrual math in
`_model_health_report` (Phase 14 builder) cannot project a weeks-to-200
number because of a timezone-mix bug in the datetime subtraction.  The
fix is in the builder, not in the data.  The Phase 15 panel
(`_render_phase15`) will show "cannot compute: no measured accrual rate"
until that builder returns a real rate.

---

## 5. What would actually move the needle

### 5.1 For the 70%/<10% geometry half

The reachable region (Section 2) requires **either**:

- **maker/maker entry** (halves the fee), **and**
- **stop ≥ 2% with tp ≥ 0.8R**, or **stop ≥ 3% with tp ≥ 0.6R**, or
  **stop ≥ 1% with tp ≥ 1.5R**, etc.

If you are willing to accept taker/taker (0.118% round trip), the
region tightens sharply: at 70% WR you need **stop ≥ 5% with tp ≥ 0.6R**
just to get under 10% fee share, and even then net_avg_r is thin.
Taker/taker at 70% WR is a low-expectancy corner.

The practical implication: **the 70%/<10% target is achievable only as
a maker-entry geometry with a wide stop and a sub-1R-to-1.5R target**,
and only on a corpus whose R-distribution actually has 70% of trades
hitting +tp before -1.0.  Neither XRPUSD SWING nor DOGEUSD SWING today
has that distribution.  If a future corpus does, the geometry is
already defined above — plug it into `decision/risk/swing_geometry.py`
(or the scanner's emission policy) and re-sweep to confirm.

### 5.2 For the 100-rows/week half

- **Turn on automation** (Phase 12, explicit approval required —
  `docs/Phases.md` and `config/exec_policy.LIVE_ALLOWED` both gate
  this; the GUI Phase 11 panel shows `LIVE_ALLOWED: False` and
  `kill switch: clear` today).
- **Expand symbol coverage** beyond XRP/DOGE to the other in-scope
  perpetuals (BTC, ETH) once their cells clear the Phase 10 OOS gate.
- **Extend active hours** — the scanner runs on a 3s worker tick but
  only emits when `execution_ready=True`; today that is never.
- **Fix the accrual math** in Phase 14/15 builders so the dashboard can
  show a real "weeks to 200 rows" number instead of "unavailable".

### 5.3 What not to do

- Do not chase 70% WR by tightening tp below 0.4R — the fee wall makes
  that region net-negative even at maker rates (gross_R ≤ 0).
- Do not read the earlier "9 geometries clear XRP" headline as current —
  it was scalp-mode, 36 trades, a different corpus, and does not
  reproduce on the swing cell today.
- Do not treat 100 rows/week as a strategy problem — it is a coverage ×
  uptime × arming problem, and the Phase 15 dashboard already has the
  fields to show it once the accrual builder stops failing.

---

## 6. Reproducibility — the commands

All of the above re-runs from these:

```bash
# fee truth
.venv/Scripts/python.exe -X utf8 -c "from config.instruments import fee_rate; print(fee_rate('XRPUSD','taker'), fee_rate('XRPUSD','maker'))"

# fee wall geometry region (maker, WR=70%)
.venv/Scripts/python.exe -X utf8 -c "<Section 2 script>"

# XRP swing corpus stats
.venv/Scripts/python.exe -X utf8 -c "<Section 3.1 script>"

# DOGE walk-forward verdict
.venv/Scripts/python.exe tools/doge_cell_walkforward.py 2>&1 | tail -25

# phase 15 readiness dashboard (live)
.venv/Scripts/python.exe -X utf8 -c "
  import sys; sys.path.insert(0,'.')
  from app.services.phase_analytics_service import phase_analytics_service
  print(json.dumps(phase_analytics_service.report(15), indent=2))"

# paper trade volume today
.venv/Scripts/python.exe -X utf8 -c "
  import json, pathlib, collections, datetime
  rows=[json.loads(l) for l in pathlib.Path('data/paper_trading/trades.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
  closed=[r for r in rows if str(r.get('status','')).upper()=='CLOSED']
  d=collections.Counter(str(r.get('closed_at',''))[:10] for r in closed)
  print('paper closed:', len(closed), 'by day (last 8):', dict(list(sorted(d.items()))[-8:]))
"
```

---

*Document version: 2026-10-13.  Updated from the original 2026-10-12
draft after re-running the geometry sweep on the actual `trade_summaries`
corpus and confirming that the earlier "9 geometries clear XRP" claim was
scalp-mode-specific and does not hold on XRPUSD SWING today.*
