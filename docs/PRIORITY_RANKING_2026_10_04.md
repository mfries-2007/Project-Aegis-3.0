# Priority ranking of remaining work

**Compiled 2026-10-04** from a full sweep of `docs/` (47 .md/.txt) plus the
repo root, cross-checked against live system state and measured rather than
assumed. Supersedes `docs/REMAINING_WORK_2026_10_03.txt` for *ordering*;
that file remains the source inventory.

## How this ranking was built

Four criteria, applied in this order:

1. **Does it block a decision?** Items that gate a verdict outrank items
   that improve a number.
2. **Is the input known good?** An item whose input is unmeasured produces
   a number that will be recomputed. Fix inputs before optimising outputs.
3. **Is it externally blocked?** External blockers are listed but not
   ranked against code work — they are not queue items.
4. **Effort vs unblocking value,** as a tiebreak only.

A note on the previous file: `REMAINING_WORK_2026_10_03.txt` was compiled
2026-10-03 and predates every finding from the 2026-10-04 session. Several
of its items are now closed or inverted (PM-3, PM-4, the 22.89x fee ratio,
meta-label shipping). Re-ordering from its structure would carry those
errors forward.

---

## P0 — blocks every claim about profitability

### P0-1. Measure the real fee tier from one real fill
**Why first:** every P&L figure in this repo rests on the 0.059%/side list
assumption, and the last artefact claiming a measured tier was **fixture
sizing, not a real fill** — 148 fills totalling $434 of notional, $2.93
per fill. Until one real fill exists, the honest state is "unmeasured", and
every downstream decision (which strategy clears fees, whether maker entry
is worth it, whether a fee-aware gate helps) is being made against a guess.

**Blocked on:** one demo/live fill with `provenance == "exchange"`.
**Effort:** hours. This is data acquisition, not engineering.
**Note:** the highest-leverage item here *because* it is cheap and it
unblocks measurement rather than adding capability.

### P0-2. Regenerate the corpus with the entry-time market context
**Why:** the corpus predates `learning/corpus_schema.py`'s 14 market
fields. PM-2's AUC and PM-3's coverage were measured on the old vintage
and **will move**. Any measurement taken now is provisional.
**Blocked on:** a research scan (~40 min per symbol/mode). No code.

### P0-3. Fix the two broken latency clocks
**Why:** `ack_to_fill_ms` records **-1,358,688,606 ms** in 76 of 77
records — a difference between incompatible clocks (epoch seconds vs
milliseconds). `decision_to_ack_ms` — *the one number that would answer the
latency question* — is null in **all 196** records.
**Why P0 and not P3:** this is a measurement bug, and a broken instrument
produces confident wrong answers. It has already produced one.
**Effort:** small, well-localised.

### P0-4. Make the test environment reliable
Full pytest collection can end in a Windows access violation on Python
3.14. `compileall` passes, which is not the same as a green suite. Every
claim in this document rests on tests that ran.
**Source:** UPGRADE_ROADMAP P0 item 1.

### P0-5. Reconcile status docs into one source
README, Phases, current_task and REAL_MONEY_READINESS disagree on Phase
9/10/11/12 status. REAL_MONEY_READINESS says Step 1 "needs
implementation" while later text says the exports exist. Decision-making
from contradictory status is how work gets duplicated.
**Source:** UPGRADE_ROADMAP P0 item 3.
---

## P1 — correctness and operational safety

### P1-1. JSONL persistence crash-safety
Single-writer locking, flush/fsync policy, atomic rotation, startup repair
of malformed lines, and a reconciliation command across JSONL + SQLite +
paper state. **Source:** THREAT_MODEL.md, UPGRADE_ROADMAP P1.

### P1-2. Replace the 80% win-rate rule with a risk-adjusted policy
Win rate alone is distorted by payoff and sample size. Require Wilson or
Bayesian bounds, positive expectancy after fees/funding/slippage, profit
factor, drawdown. **This is what would have caught the 42.85% WR account
that looked fine.** **Source:** UPGRADE_ROADMAP P0 item 4.

### P1-3. Clean the working-tree boundary
Generated PDFs, logs, DB WAL/SHM, candle datasets and temp analysis scripts
sitting alongside source. Never commit `.freebuff` mirrors or generated
trading data. **Source:** UPGRADE_ROADMAP P0 item 2.

### P1-4. Risk management enforcement (Phase 12)
Not started. Prerequisite for any real-money path.
**Source:** REAL_MONEY_READINESS.

---

## P2 — measurement and research quality

### P2-1. PM-3, PM-4 and PM-2 are decided; do not re-open without new data
All three received a recorded verdict this session:

- **PM-3 — keep, do not drop.** The "dead end" reading came from a stale
  metric. Current: predicted 0.4500 vs actual 0.4112, gap 0.0387; q=0.90
  covers 0.9096 out of sample. Time-of-day measured as near-null
  (between-group variance share ≈ 0.0000) and was correctly **not** added.
- **PM-4 — keep as research, do not adopt.** Machinery sound (9/9
  acceptance checks, occupancy [0.8314, 0.1686]). Blocked on the same
  unmeasured fee tier: "when to trade" depends on whether fee drag clears.
- **PM-2 — NO-SHIP, test-enforced.** Break-even is not an edge (−0.148R).
  `tests/test_meta_label_gate_decision.py` fails if it reaches a live path.

### P2-2. S-3 stays open — measure maker entry or a held target
The pre-registered gate **FAILED**: the only adequately powered folds all
lose (−0.128R, −0.790R, −0.252R). The in-sample +0.078R was selection on
1.8% of the corpus. The fee toll is 2.664R of gross-positive money and no
stop-width filter can fix it. Needs maker entry, or a wider stop with a
**held** target — neither measurable from this corpus.

### P2-3. Out-of-sample validation of every strategy claim
Everything measured to date is in-sample. **Blocked on uptime, not code.**

---

## P3 — speed

See `docs/DECISION_LATENCY.md`. Short version: the operator target of
15 min/150k candles is a **backtest** goal and is progressing
(1h45m → 26–32 min). Decision latency is a different problem, is already
sub-millisecond in the parts we control, and the "get to microseconds"
target is **not physically reachable** for this workload. Full reasoning,
measurements and the ranked optimisation list are in that document.

---

## Blocked externally (not queue items)

| ID | Blocker | Action |
|---|---|---|
| B-1 | Delta demo API key IP whitelisting | **Confirm whitelisting is OFF** at demo.delta.exchange. Not "add the IP" — egress IP rotates daily. |
| B-2 | Delta mainnet credentials | Provision mainnet key. |
| B-3 | Live automation approval | Explicit user approval required before any execution code. |
| B-4 | Uptime accrual | Sample accumulation gated on uptime, not code. "Uptime is the whole story." |

**Caveat on B-1:** this is the repo's record of what worked 2026-09-20,
not a statement of Delta's current policy. If whitelisting has since become
compulsory for new keys, that is a different action needing a fresh check.