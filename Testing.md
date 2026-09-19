# AEGIS Testing

## Current suite

- 41 test files under `tests/`, 330 tests collected (`python -m pytest
  -q --ignore=tests/test_position.py --ignore=tests/test_wallet.py`);
  those two files call the live exchange API at import time and need
  credentials — run them only with `.env` present.
- Desktop build: `python tools/build_exe.py` produces `dist/AEGIS/AEGIS.exe`
  (smoke-tested: boots windowed, creates data/ + notifications.log next to
  the exe; see `core/paths.py` freeze-aware paths).
- Vectorization equivalence (2026-09-20):
  `test_indicator_numpy_equiv.py` (numpy kernels match pandas
  formulas to 1e-9) and `test_series_equivalence.py` (series
  engine matches per-window path, incl. post-saturation).
  Full-pipeline decision A/B: `python -m tools.ab_compare
  [--candles N --symbol S --mode M]` - exit 0 = every decision
  row and trade identical to the legacy per-window path. Run
  after ANY engine/indicator change (see Decisions.md 2026-09-20).
- Covered areas: paper trading engine, decision engine, indicators, indicator
  engine, exchange client, Delta service, market feed, UI models, strategy
  quality, intelligence, independent strategy research, trade PnL math
  (`test_trade_pnl.py`), Excel export (`test_excel_export.py`), the learning
  database/models (`test_learning.py`), Phase 8 validation reporting
  (`test_phase8_validation.py`), Phase 9 evidence/enrichment
  (`test_phase9_evidence.py`), per-symbol backfill healing incl. JSONL
  (`test_backfill_trade_sizes.py`), trade-context carry-through, capped
  factor ledger and compact run export (`test_trade_context_and_report.py`),
  statistical validation (`test_statistical_validation.py`), and candle
  coverage/backfill (`test_candle_report.py`, `test_backfill_candles.py`).

## Known gaps (tracked, not hidden)

- **No headless tests for the `app/` GUI layer.** Pages, widgets, managers, and
  `TerminalStateService` mapping are exercised only manually today.
  Contract tests for `decision_contract.py` and `terminal_state_service.py`
  are the highest-value additions.
- **No lint or type-check gate.** `pyproject.toml` configures pytest only;
  ruff/mypy are not yet adopted. Add them to `pyproject.toml` and to the
  definition of done below when introduced.
- **No coverage measurement.** Add `pytest-cov` reporting before relying on
  coverage numbers.
- Backtest candle datasets contain continuity gaps, limiting per-strategy
  sample sizes (see `Progress.md`).

## Commands

```bash
python -m pytest                        # full suite (pyproject.toml)
python -m reports.excel_export          # export trades workbook
python -m paper_trading.validation      # Phase 8 exit-criteria report
python -m learning all                  # ingest + stats + train + evidence
python -m tools.backfill_trade_sizes    # preview legacy PnL backfill (--apply to write)
python -m tools.candle_report           # candle coverage per day per symbol
git diff --check                        # whitespace errors
```

## Definition of done

- [ ] Feature behavior manually checked in the affected desktop/backtest flow.
- [ ] Valid input, invalid input, empty data, restart, and degraded connectivity
      behavior checked where applicable.
- [ ] Unit/regression tests added for new contracts, calculations, and edge
      cases.
- [ ] Every bug fix links its regression test in `Bugs.md`.
- [ ] Existing public behavior and persisted records remain compatible.
- [ ] `python -m pytest` passes.
- [ ] `git diff --check` passes.
- [ ] Docs/schema/contracts updated when behavior or fields change.

## Pre-merge checklist

- [ ] No secrets, generated outputs (`backtest_output/`, `output.txt`,
      `tree.txt`), or unrelated files included.
- [ ] Paper, research, manual-live, and any future automation paths remain
      separated.
- [ ] Backtest results include realistic fees and clear sample-size status.
- [ ] Errors are explicit, logged, and user-visible where relevant.

## Bug-to-test rule

Every entry in `Bugs.md` with status `fixed` must name the test (or the
manual-only justification) that locks the fix in. When adding a regression
test later, update the `Bugs.md` entry in the same change.
