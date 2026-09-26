# AEGIS Engineering Rules

## Allowed and banned patterns

- **Allowed:** existing Python standard-library patterns, dataclasses,
  service-layer modules, typed state models, PySide6 widgets, JSONL storage,
  pytest, and existing exchange/market-data helpers.
- **Banned:** inventing a second persistence path, bypassing services from UI
  code, silent fallback values for required decision fields, and automatic
  strategy threshold changes from research output.
- Use existing helpers before adding duplicate calculations.

## Error handling

Validate inputs at service boundaries. Catch only errors that can be handled;
log context and surface a user-visible error for UI actions. Never swallow
exceptions with a broad empty `except`. Backtests must fail explicitly on
invalid data rather than produce success-shaped results.

## Coding style

Use `snake_case` for functions/modules, `PascalCase` for classes, and
`UPPER_SNAKE_CASE` for constants. Keep modules focused, comments sparse, and
comments limited to non-obvious reasoning. Preserve existing public interfaces
unless a migration is documented.

## Security

Never hardcode secrets. Load Delta credentials from environment variables.
Validate all external and user-controlled input server-side/service-side.
Do not log API secrets, signed payloads, or sensitive account data. Keep live
execution explicitly separated from analysis and paper trading.

## Schema rule

**Always check `Schema.md` before writing any DB query — do not invent field
names.** Update `Schema.md` in the same change when a canonical field or
record shape changes.
