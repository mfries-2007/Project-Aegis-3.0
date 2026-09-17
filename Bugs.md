# AEGIS Bug Register

Record bugs with symptom, root cause, fix, and status. Every `fixed` entry
must link the regression test that locks the fix in (see `Testing.md`). Add
new entries at the top using the template at the bottom.

---

## Missing decision fields reached the terminal UI

- **Date:** 2026-09-16
- **Severity:** high — late, opaque GUI failures during normal analysis
- **Symptom:** Missing decision keys caused late, opaque failures while
  constructing `AIState`.
- **Repro:** Run live analysis with a decision payload missing any required
  key; the terminal fails while building UI state instead of at the service
  boundary.
- **Root cause:** The terminal consumed the decision mapping without
  validating its required contract.
- **Fix applied:** Added `app/services/decision_contract.py` and validation in
  `TerminalStateService` before GUI state construction.
- **Regression test:** none yet — *manual-only justification:* failure path is
  GUI construction; add `tests/test_decision_contract.py` covering missing-key
  and bad-lifecycle cases (highest-value pending test, see `Testing.md`).
- **Status:** fixed

## Completed-trade PnL ignored position size

- **Date:** 2026-09-17
- **Severity:** high — every stored live-tracked PnL was wrong by the position
  size factor, corrupting win-rate history and any future training data
- **Symptom:** A 0.001 BTC long from 60000 to 70000 recorded PnL 10000 instead
  of 10; leverage had no representation at all.
- **Repro:** Open any signal-tracked trade with a small quantity and close it;
  `trades.pnl` equals the price difference.
- **Root cause:** `TradeManager.close_trade()` computed `exit - entry` and
  `open_trade` never received quantity or leverage.
- **Fix applied:** PnL is now `quantity x price difference - fees`; quantity
  and leverage flow from the decision through signal records into
  `open_trade`; `pnl_per_unit` preserves the raw difference; result labels
  derive from net PnL; SQLite gained `quantity`/`leverage`/`fees`/
  `pnl_per_unit` columns with a runtime migration and backfill tool.
- **Regression test:** `tests/test_trade_pnl.py` (monetary PnL, fees, R
  multiple, break-even label, database roundtrip).
- **Status:** fixed

## Manual and system paper trades were indistinguishable

- **Date:** 2026-09-16
- **Severity:** medium — contaminated strategy research when sources mixed
- **Symptom:** Opening decision contexts were all stored with the generic
  `PAPER` source.
- **Repro:** Open one trade from the terminal and one via the automated
  candidate path; both contexts recorded source `PAPER`.
- **Root cause:** `PaperTradingEngine.open_candidate()` hard-coded the context
  source and the terminal did not identify its entry origin.
- **Fix applied:** Added validated `PAPER_MANUAL` and `PAPER_SYSTEM` sources;
  terminal entries are labelled `PAPER_MANUAL`; unknown sources raise
  `ValueError`.
- **Regression test:** `tests/test_paper_trading.py::test_manual_and_system_sources_are_persisted_separately`
  and `::test_unknown_trade_source_is_rejected`.
- **Status:** fixed

## Backtest launcher output hid strategy diagnostics

- **Date:** 2026-09-16
- **Severity:** medium — backtest review decisions were made on aggregates only
- **Symptom:** Redirected launcher files showed only aggregate performance.
- **Repro:** Run any of the four symbol/mode launchers and inspect the
  redirected output; no strategy ranking or trade ledger appears.
- **Root cause:** The four symbol/mode launchers did not print the report's
  strategy ranking, strategy statistics, or trade summaries.
- **Fix applied:** Added a shared launcher report formatter with strategy
  ranking, fee-aware details, sample-size status, and trade ledger output.
- **Regression test:** none yet — *manual-only justification:* output
  formatting only; covered by manual launcher review.
- **Status:** fixed

---

## Template

```markdown
## [Short title]

- **Date:** [YYYY-MM-DD]
- **Severity:** [critical | high | medium | low]
- **Symptom:**
- **Repro:** [steps or "not reproducible after fix"]
- **Root cause:**
- **Fix applied:**
- **Regression test:** [tests/test_x.py::test_y or "none yet — justification"]
- **Status:** [fixed | open | wontfix]
```
