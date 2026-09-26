# Contributing to AEGIS

## Development Setup

1. Clone the repository and navigate to the project root.
2. Create a virtual environment: `python -m venv .venv`
3. Activate it: `.venv\Scripts\activate` (Windows) or `source .venv/bin/activate` (Unix).
4. Install dependencies: `pip install -r requirements.txt`
5. Copy `.env.example` to `.env` and configure required variables (see `Environment.md`).
6. Verify setup: `python -m pytest tests/ -q`

## Branching

- `main` — stable, tested code only.
- `phase/<name>` — feature branches for phase-level work (e.g., `phase/paper-trading-safety`).
- `fix/<description>` — bug fix branches.
- `docs/<description>` — documentation-only changes.

Always branch from `main`. Keep branches short-lived.

## Commit Conventions

Use imperative mood in commit messages:

- `Add paper trading execution mode gate`
- `Fix direction variable ordering in walk-forward`
- `Update README Phase 8 section`
- `Remove legacy auto-trade path`

Prefix with the affected area when useful:

- `backtest: fix fee_rate parameter mismatch`
- `analysis: repair spliced edit corruption`
- `docs: populate Decisions.md with ADRs`

## Coding Standards

Follow the rules defined in `Rules.md`:

- **Variables/functions:** `snake_case`
- **Classes:** `PascalCase`
- **Constants:** `UPPER_SNAKE_CASE`
- No hardcoded secrets — use environment variables via `python-dotenv`.
- Check `Schema.md` before writing any database queries or JSONL record structures.
- Use `dataclasses`, `Enum`, and `typing` for structured data.
- Prefer `pathlib.Path` over string concatenation for file paths.

## Testing

All changes must pass the full test suite before merge.

```bash
python -m pytest tests/ -q
```

- Write tests for new logic in `tests/` using `pytest` and `tmp_path` fixtures.
- Do not modify existing tests unless fixing a pre-existing bug (document the fix).
- Target: all tests green, zero regressions.
- Run `get_errors` equivalent (IDE diagnostics) on modified files before committing.

## Pre-Merge Checklist

Per `Testing.md` definition of done:

- [ ] All tests pass (`python -m pytest tests/ -q`)
- [ ] No lint/type errors in modified files
- [ ] Schema compliance verified if touching data structures
- [ ] Documentation updated if behavior changed (README, Decisions, Progress)
- [ ] No GUI modifications without explicit approval (GUI is frozen per project policy)
- [ ] Paper trading changes validated in both ANALYSIS and PAPER modes

## Architecture Constraints

- **Desktop-only:** No HTTP backend, no web server, no cloud services.
- **Delta Exchange only:** No other exchange integrations.
- **No GUI changes:** The PySide6 UI is frozen. All contributions should target backend, services, data layer, testing, or documentation.
- **ANALYSIS vs PAPER:** Understand the execution mode separation. ANALYSIS mode is read-only. PAPER mode enables virtual trade persistence. Never bypass this gate.
- **Fee-aware calculations:** All PnL computations must include transaction costs. Gross-only reporting is incorrect.

## Pull Request Process

1. Ensure your branch is rebased on latest `main`.
2. Verify all tests pass locally.
3. Describe what changed, why, and how to verify it.
4. Reference any related bugs from `Bugs.md` or phases from `Phases.md`.
5. Update `Progress.md` if completing a pending item.
6. Update `Decisions.md` if introducing an architectural decision.

## File Organization

- `app/` — UI and application layer (do not modify widgets without approval)
- `app/services/` — Business logic services
- `backtesting/` — Strategy research and historical analysis
- `config/` — Constants, settings, logging configuration
- `core/` — Shared utilities, exceptions, paths
- `data/` — Runtime data directory (JSONL files, SQLite DB)
- `decision/` — Decision pipeline modules
- `exchange/` — Delta Exchange API client
- `indicators/` — Technical indicator computations
- `market_data/` — Candle ingestion and normalization
- `paper_trading/` — Virtual trade engine
- `risk/` — Risk management calculations
- `storage/` — Data persistence layer
- `strategy/` — Trading strategy definitions
- `tests/` — Test suite

</content>